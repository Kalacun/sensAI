# Boxing Assistant — Data → Model Pipeline (move classifier)

End-to-end explanation of how raw STM32 binary logs become predictions, with the reasoning behind every choice. Mirrors the scripts in this directory: `decode_logger_data.py`, `prepare_dataset.py`, `visualize_segmentation.py`, `models.py`, `train_move.py`.

---

The saved results below describe the bundled dataset/checkpoints. They do not
establish cross-subject or hardware performance. Sensor rates/scales and magnetometer
byte order are decoder assumptions; the firmware is not included. In particular,
`recorder/recorder_ui.py` and `sis.py` display accel with a different scale from the
training decoder. Do not recalibrate one path without checking firmware and retraining.

Recorder captures can be processed without moving them: from the repository root,
run `python training/decode_logger_data.py recorder/captured_data`, then
`python training/prepare_dataset.py --data-root recorder/captured_data --out training/dataset-new.npz`.
Move folder names are case-insensitive; correctness folders remain `correct`/`incorrect`.
The web app loads `.pt` weights plus the matching dataset scaler. There is no MCU/ONNX
model export step. Spectrogram export scripts produce images, not deployable models.
Uploaded files share full-recording preprocessing with training. Live inference estimates
alignment/filtering on a short window and uses packet-local accel interpolation/holding;
it needs separate validation on the device. Decoded times use nominal sensor rates,
not packet timestamps, so skipped packets compress the time axis.

## 0. Pipeline at a glance

```
.bin (STM32 logger)
   │  decode_logger_data.py   (CRC + chunk decode + sensor scaling)
   ▼
.npz  { y_gyro, t_gyro, y_acc, t_acc, y_mag, t_mag }     ← raw per-sensor arrays
   │  prepare_dataset.py
   │   ├─ resample accel onto gyro grid (100 Hz)
   │   ├─ frame alignment (gravity → +z)
   │   ├─ gyro bias removal (per-recording mean)
   │   ├─ HPF accel @ 0.5 Hz (residual gravity)
   │   ├─ peak detection on |gyro|  →  punch indices
   │   ├─ window extraction (100 samples, peak-centred)
   │   ├─ by-file stratified train/val split
   │   └─ global per-channel std scaling (fit on train only)
   ▼
dataset.npz  { X_train, y_move_train, y_correct_train, … }   ← model-ready tensors
   │  train_move.py
   │   ├─ on-the-fly augmentation (shift, noise, SO(3), amplitude)
   │   ├─ 4 architectures: MLP / TinyCNN / DilatedCNN / CRNN
   │   ├─ AdamW + CosineAnnealing
   │   └─ best-val-acc checkpoint
   ▼
runs/move_classifier/  { weights, plots, metrics.json }
```

---

## 0.5. Mapping to the normalization assignment

The course assignment for the **data preprocessing / normalization** step lists five
families of operations as suggestions: cleaning, resampling, amplitude normalization,
synchronization, filtering. Below is exactly which function in our pipeline implements
each — and why. Detailed reasoning lives in §2.

| Assignment topic | Where it lives | What it does | Why |
|---|---|---|---|
| **Synchronization** (časovna poravnava) | `prepare_dataset.resample_to_grid` | Linearly interpolates accel (25 Hz) onto gyro's 100 Hz time grid via `np.interp` | Gyro, accel, mag come at different rates — models want one rectangular tensor with all channels at the same timestamps |
| **Resampling** (prevzorčenje) | same function | Brings everything to the **gyro rate (100 Hz)** | Gyro carries the cleanest punch-onset cue; downsampling to 25 Hz would smear it |
| **Cleaning** (čiščenje) — orientation noise | `estimate_gravity_direction` + `rotation_to_canonical_down` | Detects the user's "rest" moment, rotates every sample so gravity points to `+z` (Rodrigues' formula) | Removes the "user fastened the strap slightly differently this session" noise — biggest single source of unwanted variability |
| **Cleaning** (čiščenje) — gyro bias | `preprocess` (inline: `gyro -= gyro.mean(axis=0)`) | Subtracts the per-recording mean from each gyro axis | MEMS gyros have a few °/s static bias that drifts between power-ups; over a balanced 10 s session the recording mean is a clean bias estimate |
| **Filtering** (filtriranje) | `highpass` (4th-order Butterworth, zero-phase) | High-passes the accel at 0.5 Hz | Removes residual gravity drift (the gravity vector slowly moves during a punch because the wrist rotates) while preserving punch dynamics in the 5–30 Hz band |
| **Amplitude normalization** (normalizacija amplitude) — between sensors | `scaler_std` (global per-channel std, fitted on TRAIN only) | Divides each channel by its training-set std → all 6 channels reach ≈ unit variance | Gyro (≈ ±200 °/s) and accel (≈ ±20 m/s²) live on very different scales; the model needs them roughly equalised for stable gradients |
| **Amplitude normalization** (normalizacija amplitude) — between recordings | same scaler (global, NOT per-recording) | Keeps the relative amplitude between recordings intact; only equalises across channels | Per-recording z-score would destroy "weak punch" information needed by the future correctness head. See §6. |

**Common parameters across team members**: all of `TARGET_HZ`, `HPF_HZ`,
`PEAK_MIN_DIST_SECS`, `WINDOW_SECS` are module-level constants in `prepare_dataset.py`,
so the whole team uses identical preprocessing by importing from the same file. The
fitted `scaler_std` is saved with the dataset (`dataset.npz`) so it can be re-applied
verbatim to any future recording.

**Demo script** (`demo_preprocessing.py`) takes one decoded `.npz` and renders the
effect of each step on its own subplot row — see §13.

---

## 1. Decoding (`decode_logger_data.py`)

The MCU writes a custom binary stream: `0xFFFF` sync marker + 1-byte direction + payload with byte-stuffing (`0xFE` escape) + CRC-16 (ANSI). Each packet contains a 32-bit timestamp and chunks identified by sensor ID (gyro 0x01, accel 0x02, mag 0x03). Sample format is little-endian `<hhh` for gyro and accel, big-endian `>hhh` for mag (yes, the MCU side is inconsistent — this is exactly what the decoder is reproducing).

**Scaling factors** (applied at decode time):
- Gyro: `8.75e-3` deg/s per LSB → typical ±245 °/s full-scale on LSM6DSL at 250 dps mode.
- Accel: `9.8e-4` per LSB → values come out roughly in m/s² (the numerical scale used by the bundled models; its physical calibration needs firmware confirmation).
- Mag: `1.5e-3` Gauss per LSB.

The batch mode walks `*.bin` files recursively and writes a `.npz` per file with `y_<sensor>` (samples × 3) and `t_<sensor>` (1-D time vector starting at 0 at the sensor's nominal rate: 100/25/10 Hz).

**Why decode to .npz first** rather than train directly from .bin: decoding is the slow part (per-byte stuffing, CRC). Caching to .npz means we can iterate on preprocessing/training without re-paying that cost.

---

## 2. Preprocessing (`prepare_dataset.preprocess`)

### 2.1 Resampling everything to 100 Hz

Gyro 100 Hz, accel 25 Hz, mag 10 Hz. Models want one rectangular tensor. We linearly interpolate accel onto gyro's `t_gyro` grid via `np.interp`.

**Why pick gyro's rate (not the lowest)?** The punch peak in gyro is the cleanest segmentation cue. Downsampling everything to 25 Hz would smear that peak across fewer samples and degrade accuracy.

**Why drop magnetometer?** 10 Hz is too slow for a 200 ms punch; the mag traces are dominated by low-frequency drift that has no direct relation to the movement. Keeping it would force aggressive interpolation and add noise.

### 2.2 Frame alignment to canonical "down"

The 3D-printed strap can be put on the forearm in many slightly different orientations. Without correction, the gyro axis that lights up during a jab depends on how the user fastened the strap that day.

Algorithm:
1. Find the quietest 0.3 s stretch of the recording (where `np.convolve(|gyro|, ones/win)` is smallest) — that's the user's "rest" moment.
2. Mean accel during rest ≈ gravity vector in the **sensor frame**.
3. Rodrigues' formula builds rotation `R` mapping that gravity direction onto `(0, 0, 1)`.
4. Apply `R` to **both** gyro and accel for every sample.

After this, "down is down" for every user. **This fixes 2 of 3 degrees of freedom** — pitch and roll. Yaw around gravity is undetermined (no compass, no known reference direction); we leave it free and rely on rotation augmentation at training time to make the model invariant to it.

### 2.3 Gyro bias removal

MEMS gyros have a static bias of a few °/s that drifts between power-ups. We subtract the per-recording mean. Justified because over a ~10 s session with balanced rotational motion, the true mean rotational velocity is ~0, so the recording mean is a clean bias estimate.

### 2.4 Linear accel via high-pass filter

Frame alignment fixes gravity *at the rest moment*, but during a punch the wrist rotates → the sensor-frame gravity vector drifts. We can't track it without a full attitude filter (Madgwick/Mahony), and we don't need to: a 4th-order Butterworth high-pass at 0.5 Hz removes the slowly varying residual without disturbing punch dynamics (which live in the 5–30 Hz band). We use `scipy.signal.sosfiltfilt` for **zero-phase filtering** — important because we segment on peak locations afterwards and don't want them shifted.

**End result of preprocessing**: a `(T, 6)` array at 100 Hz where channels 0–2 are bias-corrected gyro and channels 3–5 are linear acceleration, all in a frame where +z is up.

---

## 3. Punch segmentation (`prepare_dataset.detect_peaks`)

The recordings are 10-second multi-punch sessions, not isolated punches. We split them by finding gyro-magnitude peaks.

`scipy.signal.find_peaks` with three constraints:
- **Height ≥ mean + 1σ**: must rise meaningfully above the recording's baseline.
- **Prominence ≥ 1σ**: must stand out from neighbours — kills double-detection on a single peak's shoulders.
- **Min distance 0.4 s** (40 samples): physical lower bound on how fast a person can throw two distinct punches.

Fallback: if no peaks pass, take `argmax(|gyro|)` so a recording is never silently dropped.

Why on `|gyro|` and not `|accel|`? Punches are predominantly **rotational** at the wrist. Accel peaks are noisier (gravity transients, hand-impact spikes that survive the HPF) and less reliable as a punch marker. Verified by inspecting `segmentation_check/*.png` — gyro magnitude has a clean unimodal peak per punch.

---

## 4. Windowing

Fixed **100-sample (1.0 s) window centred on each peak**:
- 1.0 s comfortably contains windup (~200 ms) + impact + return (~400 ms), which from the plots is ~600 ms total.
- Centring (rather than left-aligning) gives the model symmetric context. This matters for the future correctness head, which probably keys off the return trajectory.
- Windows where `peak ± 50` falls off the recording are dropped — a handful of edge cases.

This converts 156 multi-punch recordings into **1218 individual punch windows**.

---

## 5. Train / val split

By-file, stratified on `(move, correctness)`, 80 / 20 split (967 train / 251 val).

**Why by-file is non-negotiable**: ~8 windows from the same recording share *everything* — person, session, fatigue, strap orientation, recording-day pose. Random per-window splitting would let a model memorise those features and inflate val accuracy. By-file splitting prevents overlap of recording files; it does not guarantee different people or independent recording sessions.

**Stratification** preserves per-class proportions across the split: the 2.7:1 correct:incorrect imbalance and the per-move counts are all conserved.

---

## 6. Scaling

**Global per-channel std, fitted on training windows only.** Mean is not subtracted (gyro bias was already removed; accel HPF guarantees mean ≈ 0). The fitted std vector — `scaler_std = [65.9, 52.9, 64.7, 7.1, 5.9, 7.4]` — is saved with the dataset and must be re-applied to any new test data exactly as is.

**Why not per-recording z-score**: it would destroy absolute amplitude information. For move classification that's fine, but the correctness head will need amplitude ("weak punch") so we keep one consistent scaler everywhere.

**Why fit only on train**: standard ML hygiene. Computing stats over val data leaks distributional information into the training pipeline.

---

## 7. Augmentation (`train_move.augment`)

Applied per-sample, on the CPU, inside `Dataset.__getitem__`. Fresh perturbation every epoch. Four operations:

| Operation | Range | Reason |
|---|---|---|
| Time shift | ±8 samples (zero-pad gap) | Peak detection has jitter — the model shouldn't depend on the punch being exactly at index 50 |
| Gaussian noise | σ = 0.05 (post-scaling) | Sensor noise varies recording-to-recording |
| Small SO(3) rotation | ±0.2 rad (~11°), prob 0.7 | Compensates for the yaw ambiguity left after gravity alignment |
| Amplitude scale | ×[0.9, 1.1], prob 0.5 | Punch intensity variation. **Only valid for the move classifier — remove this when training correctness** |

The rotation is the most important one. We build `R` via Rodrigues' formula and apply it jointly to the gyro and accel sub-vectors (channels 0–2 and 3–5).

We don't time-warp (requires resampling, marginal value here). We don't mixup (the class boundary in IMU space is well-defined; mixup tends to hurt on small datasets like this).

---

## 8. Model architectures (`models.py`)

All four take `(B, 100, 6)` and produce 4 logits. PyTorch convention is `(B, C, T)`, so each model transposes internally.

| Model | Idea | Params | Receptive field |
|---|---|---|---|
| **MLP** | Flatten 600-D vector, 2 hidden layers (128, 64). No time-structure prior. | 85k | full window |
| **TinyCNN** | 3 conv blocks (k=7,5,3) with maxpool, GAP, linear. Standard HAR architecture. | 37k | ~30 samples after pooling |
| **DilatedCNN** | 4 conv blocks (k=5) with dilations 1,2,4,8. No pooling — keeps temporal resolution. | 105k | 1+4·(1+2+4+8) = 61 samples (~0.6 s) |
| **CRNN** | 2 conv blocks + bidirectional GRU (hidden 64). Models event ordering explicitly. | 62k | full window via GRU |

The MLP is the **baseline floor** — if it's already at 86%, that's information: "the features are largely linearly separable after preprocessing." A model that beats the MLP is buying something with its inductive bias.

**TinyCNN** is the most parameter-efficient and would be the candidate for on-device STM32 deployment (37k params → ~150 kB at float32, ~40 kB at int8).

**DilatedCNN** trades depth for receptive field: by the last layer, every output sees ~600 ms of context — the full punch arc — without ever downsampling. This is the architecture I'd pick if you want maximum accuracy and don't care about MCU deployment.

**CRNN** is included as a "sequence model" sanity check. If event ordering matters more than spatial pattern, CRNN should win. (Spoiler: it ties with DilatedCNN but trains slower.)

---

## 9. Training (`train_move.py`)

- **Optimizer**: AdamW, `lr=1e-3`, `weight_decay=1e-4`. Standard for sub-1M-param models.
- **Schedule**: CosineAnnealingLR over 80 epochs. Smooth, no tuning.
- **Loss**: cross-entropy.
- **Batch**: 64 (15 steps/epoch — fast).
- **Best-checkpoint**: save by best val accuracy, not last epoch. Models overfit, so the final epoch isn't the best.
- **Device**: MPS on this Mac (`torch.backends.mps`). ~10–30 s per model end-to-end.
- **Seed**: 42 set on torch + numpy at the start of each model so runs are reproducible.

We don't use class weights (move classes are balanced). We don't use label smoothing (would help with overfitting — listed in §11 as a future tweak).

---

## 10. Results

Best validation accuracy after 80 epochs:

| Model | Params | Best val_acc | Train time |
|---|---|---|---|
| MLP | 85k | **0.865** | 10 s |
| TinyCNN | 37k | **0.884** | 15 s |
| DilatedCNN | 105k | **0.900** | 22 s |
| CRNN | 62k | **0.892** | 30 s |

See `runs/move_classifier/plots/comparison_val.png`, `comparison_per_class.png`, and per-model `*_curves.png` / `*_confusion.png`.

### Per-class accuracy (best model: DilatedCNN)

| Class | Acc | Most common error |
|---|---|---|
| JAB | 100% | — |
| CROSS | 84% | 10% predicted JAB |
| HOOK | 86% | 5% each to JAB, CROSS, UPPERCUT |
| UPPERCUT | 90% | 10% predicted HOOK |

**JAB ↔ CROSS confusion** is the dominant error. Both are straight punches; the only difference is dominant hand (jab = lead, cross = back). The IMU is on one forearm — if it's on the back arm, every cross has a big gyro signal, every jab has little. If it's on the lead arm, the inverse. With recordings mixing both placements, the classes look very similar geometrically. This is a possible recording-protocol explanation; hand placement is not established by the stored labels.

**HOOK ↔ UPPERCUT confusion** is the secondary error. Both involve forearm rotation around a non-straight axis. The discriminator is the gravity-relative direction of the swing (horizontal for hook, vertical for uppercut), which our frame-alignment preserves — but improvement with more data needs evaluation.

---

## 11. Analysis: what the training curves reveal

Looking at the DilatedCNN curves (representative of all CNN models):

- **Train loss → 0.02 by epoch 50, train accuracy → 100%**. The model has the capacity to memorise the training set.
- **Val accuracy plateaus around epoch 25** and oscillates between 85–90% for the remaining 55 epochs.
- **Val loss starts climbing while train loss is still falling** — the textbook overfitting signature.

This means **80 epochs is too many** for current dataset size; we're saved only by saving the best checkpoint. With more data, the val curve should keep rising past epoch 30.

### Improvements (in expected impact order)

1. **More data**, especially from more people. Whether additional data closes the gap must be measured.
2. **Early stopping** at `patience=15` epochs on val accuracy. Saves time and produces a model that's clearly converged.
3. **Label smoothing** (`CrossEntropyLoss(label_smoothing=0.1)`). Prevents the model from becoming over-confident on training examples it has memorised. Its effect on this dataset has not been measured.
4. **Stronger augmentation**: increase rotation range to ±0.35 rad, add mild time-warp (resample window with rate factor uniform in [0.9, 1.1]).
5. **A smaller DilatedCNN** (halve channel counts) — its 105k params on 967 training samples is ~108 parameters per training window; closer to 1 sample per param is healthier on this kind of problem.
6. **Two-sensor setup** to break the JAB/CROSS tie. If you wear an IMU on each wrist, you can tell which hand moved. The current single-strap design fundamentally limits this distinction.
7. **Ensemble** the best two models (DilatedCNN + CRNN) — averaging logits costs inference time; any accuracy gain requires evaluation. Cheap if you're not deploying to MCU.

### Don't bother with

- **A bigger model**. Capacity isn't the bottleneck (training accuracy is already 100%).
- **A pretrained HuggingFace model fine-tuned on IMU data**. The handful of IMU foundation models out there target phone-pocket HAR (walking, sitting, climbing); they'd transfer poorly to fast wrist-strapped punches and bring 100× more parameters than necessary.

---

## 12. Files produced

```
dataset.npz                          # all train+val windows + scaler
runs/move_classifier/
  metrics.json                       # numerical summary of every run
  weights/<model>_best.pt            # best-val-acc state dicts (load with torch.load)
  plots/<model>_curves.png           # per-model loss + accuracy curves
  plots/<model>_confusion.png        # per-model val confusion matrix
  plots/comparison_val.png           # all 4 val accuracy curves overlaid
  plots/comparison_per_class.png     # grouped bar chart of per-class accuracy
segmentation_check/                  # PNGs verifying peak detection (per file)
preprocessing_demo/                  # NEW — per-step visualisation of normalization
  all_steps.png                      #        one row per pipeline stage
  before_after.png                   #        raw vs. final, side-by-side
  hpf_spectrum.png                   #        Welch PSD before/after the 0.5 Hz HPF
  amplitude_normalization.png        #        bar chart of the per-channel std scaler
```

---

## 13. Preprocessing demo (`demo_preprocessing.py`)

Course requirement: *"Pripravite tudi Python skripto, ki bo demonstrirala delovanje
in prikazala primer, iz katerega bo jasno razviden učinek predobdelave."*

Run:
```bash
python demo_preprocessing.py
# optional: --source data/CROSS/correct/<other-file>.npz --out-dir other-dir/
```

The script takes one decoded `.npz` file, runs each preprocessing step **separately**
(reusing the functions exported by `prepare_dataset.py` — no duplicated logic), and
saves four figures into `preprocessing_demo/`:

| File | Shows |
|---|---|
| `all_steps.png` | One row per pipeline stage (raw → resample → frame align → gyro bias → HPF). For each row, gyro on the left, accel on the right. The DC offset on accel z (gravity) is clearly visible at the top and disappears after frame alignment + HPF. |
| `before_after.png` | Side-by-side direct comparison: raw decoded vs. final preprocessed. Most striking effect: the accel z baseline drops from ≈ +10 (gravity) to ≈ 0 (linear-accel only). |
| `hpf_spectrum.png` | Welch PSD of accel before and after the 0.5 Hz HPF — verifies the filter only attenuates sub-Hz energy and leaves the punch band (5–30 Hz) intact. |
| `amplitude_normalization.png` | Bar chart of the fitted `scaler_std` per channel — visualises why amplitude normalization is needed (gyro stds ≈ 60, accel stds ≈ 7). |

The demo overwrites figures with the same names in its output directory. It does **not** write to `dataset.npz` and does **not** modify any pipeline
file — it is read-only over the existing artefacts. Running it before or after
`train_move.py` has no effect on training.

---

## 14. What to do next

1. **Record cross-subject data**. Until val data comes from people not in train, all numbers above are an upper bound. The user's plan to record more data is the highest-impact next step.
2. **Decide deployment target**. If on-MCU: stick with TinyCNN (37k params, int8-quantizable). If on-phone: DilatedCNN (105k params is trivial).
3. **Move to the correctness head**. Reuse the preprocessing pipeline; *remove the amplitude-scaling augmentation* (it would destroy the "weak punch" signal); train per-move binary heads OR a multi-task head on top of a shared backbone. The class imbalance (~2.7:1) and small per-move correctness-labelled count (~30–60 per move) mean class-weighted loss is essential and accuracy may settle considerably lower than the move classifier.
