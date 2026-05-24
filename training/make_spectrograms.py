#!/usr/bin/env python3
"""Pretvorba 1D IMU signalov v 2D spektrograme (slike) z uporabo ST-DFT.

Iz dataset.npz (1D okna) zgenerira dataset_spec.npz, kjer je vsako okno
predstavljeno z dvema RGB slikama:
    * Žiroskop:    R = ω_x,  G = ω_y,  B = ω_z
    * Pospeškomer: R = a_x,  G = a_y,  B = a_z

ST-DFT parametri so fiksni (vsi člani skupine morajo uporabiti iste vrednosti).
Original (1D) dataset in obstoječi training loop ostaneta nedotaknjena.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from scipy import signal

# ----- ST-DFT parametri (uskladimo v skupini) -----
FS = 100.0       # vzorčevalna frekvenca po prej-pripravi (gyro grid)
NPERSEG = 32     # 0.32 s segmenti — krajši od trajanja udarca (~0.3–0.6 s)
NOVERLAP = 28    # 87.5 % prekrivanja → hop = 4 vzorce → 0.04 s časovne ločljivosti
NFFT = 64        # zero-padding za bolj gladek frekvenčni prikaz (65 binov, 0–50 Hz)
WINDOW = "hann"  # standardno okno za STDFT

# Dinamični razpon za log-magnitude → uint8.
# Polnimo iz percentilov treninga ob prvem zagonu (glej compute_log_range).
DEFAULT_VMIN_DB = -40.0
DEFAULT_VMAX_DB = 20.0


def window_to_spectrogram(window: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """window: (T, C). Vrne (f, t, S) kjer S ima obliko (F, T_out, C) — magnituda."""
    f_axis = t_axis = None
    chans = []
    for c in range(window.shape[1]):
        f_axis, t_axis, Sxx = signal.spectrogram(
            window[:, c], fs=FS,
            window=WINDOW, nperseg=NPERSEG,
            noverlap=NOVERLAP, nfft=NFFT,
            mode="magnitude",
        )
        chans.append(Sxx)
    return f_axis, t_axis, np.stack(chans, axis=-1)


def log_magnitude_db(spec: np.ndarray, eps: float = 1e-8) -> np.ndarray:
    """20·log10(|S| + eps)  — log kompresija."""
    return 20.0 * np.log10(spec + eps)


def to_uint8(log_spec: np.ndarray, vmin_db: float, vmax_db: float) -> np.ndarray:
    """Klip na [vmin, vmax] dB, nato linearno preslikamo v [0, 255] in pretvorimo v uint8."""
    log_spec = np.clip(log_spec, vmin_db, vmax_db)
    norm = (log_spec - vmin_db) / (vmax_db - vmin_db)
    return (norm * 255.0).astype(np.uint8)


def compute_log_range(X_train: np.ndarray, q_low: float = 1.0, q_high: float = 99.5) -> tuple[float, float]:
    """Določi globalni dinamični razpon iz trening podatkov.

    Uporabimo nizek (1 %) in visok (99.5 %) percentil log-magnitude vrednosti čez
    vsa trening okna — robustno proti osamelcem in zagotavlja, da bodo skoraj vse
    vrednosti znotraj uint8 razpona po pretvorbi.
    """
    sub = X_train[:: max(1, len(X_train) // 200)]   # podvzorči, da je hitreje
    log_vals = []
    for w in sub:
        _, _, S = window_to_spectrogram(w)
        log_vals.append(log_magnitude_db(S).ravel())
    arr = np.concatenate(log_vals)
    return float(np.percentile(arr, q_low)), float(np.percentile(arr, q_high))


def spec_to_rgb_pair(window: np.ndarray, vmin_db: float, vmax_db: float):
    """Iz (T, 6) okna naredi dve RGB sliki: (gyro_img, accel_img, f, t).

    Vsaka slika je oblike (F, T_out, 3) uint8. Frekvenčna os je shranjena 'naravno'
    (vrstica 0 = najnižja frekvenca); za prikaz uporabimo origin='lower'.
    """
    f, t, S = window_to_spectrogram(window)
    log_S = log_magnitude_db(S)
    img8 = to_uint8(log_S, vmin_db, vmax_db)
    return img8[..., :3], img8[..., 3:], f, t


def plot_example(window: np.ndarray, class_name: str, correctness: int, src: str,
                 vmin_db: float, vmax_db: float, out_path: Path) -> None:
    gyro_img, acc_img, f, t = spec_to_rgb_pair(window, vmin_db, vmax_db)

    fig = plt.figure(figsize=(13, 5.5), constrained_layout=True)
    gs = fig.add_gridspec(2, 3, height_ratios=[1.0, 1.2])

    # časovni potek (sanity check, da se ujema z dogodkom v spektrogramu)
    ax_t = fig.add_subplot(gs[0, :])
    t_signal = np.arange(window.shape[0]) / FS
    for c, name, color in zip(range(3), ["ω_x", "ω_y", "ω_z"], ["r", "g", "b"]):
        ax_t.plot(t_signal, window[:, c], color=color, lw=1.0, label=name)
    for c, name, color in zip(range(3, 6), ["a_x", "a_y", "a_z"], ["r", "g", "b"]):
        ax_t.plot(t_signal, window[:, c], color=color, lw=1.0, alpha=0.35, linestyle="--", label=name)
    ax_t.set(xlabel="čas [s]", ylabel="amplituda (normalizirana)",
             title=f"1D signal:  {class_name}  (correctness={correctness})  •  {src}")
    ax_t.legend(ncol=6, loc="upper right", fontsize=8)
    ax_t.grid(alpha=0.3)

    ax_g = fig.add_subplot(gs[1, 0])
    ax_g.imshow(gyro_img, origin="lower", aspect="auto",
                extent=[t[0], t[-1], f[0], f[-1]])
    ax_g.set(xlabel="čas [s]", ylabel="frekvenca [Hz]",
             title="Žiroskop  (R=ω_x, G=ω_y, B=ω_z)")

    ax_a = fig.add_subplot(gs[1, 1])
    ax_a.imshow(acc_img, origin="lower", aspect="auto",
                extent=[t[0], t[-1], f[0], f[-1]])
    ax_a.set(xlabel="čas [s]", ylabel="frekvenca [Hz]",
             title="Pospeškomer  (R=a_x, G=a_y, B=a_z)")

    ax_p = fig.add_subplot(gs[1, 2])
    f1, t1, S1 = signal.spectrogram(window[:, 0], fs=FS, window=WINDOW,
                                    nperseg=NPERSEG, noverlap=NOVERLAP, nfft=NFFT,
                                    mode="magnitude")
    im = ax_p.pcolormesh(t1, f1, 20 * np.log10(S1 + 1e-8),
                         shading="auto", cmap="magma",
                         vmin=vmin_db, vmax=vmax_db)
    ax_p.set(xlabel="čas [s]", ylabel="frekvenca [Hz]",
             title="Žiroskop ω_x  (dB)")
    fig.colorbar(im, ax=ax_p, label="dB")

    fig.savefig(out_path, dpi=130)
    plt.close(fig)


def build_arrays(X: np.ndarray, vmin_db: float, vmax_db: float) -> tuple[np.ndarray, np.ndarray]:
    """Vrne (X_gyro_img, X_accel_img) — uint8 arrayje oblike (N, F, T, 3)."""
    sample_g, sample_a, _, _ = spec_to_rgb_pair(X[0], vmin_db, vmax_db)
    F_, T_ = sample_g.shape[:2]
    Xg = np.empty((len(X), F_, T_, 3), dtype=np.uint8)
    Xa = np.empty((len(X), F_, T_, 3), dtype=np.uint8)
    for i, w in enumerate(X):
        g, a, _, _ = spec_to_rgb_pair(w, vmin_db, vmax_db)
        Xg[i] = g
        Xa[i] = a
    return Xg, Xa


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset", type=Path, default=Path("dataset.npz"))
    parser.add_argument("--out", type=Path, default=Path("dataset_spec.npz"))
    parser.add_argument("--examples-dir", type=Path, default=Path("spectrograms_examples"))
    parser.add_argument("--examples-per-class", type=int, default=2)
    parser.add_argument("--vmin-db", type=float, default=None,
                        help="Spodnja meja dB za uint8 mapping (privzeto: določeno iz treninga).")
    parser.add_argument("--vmax-db", type=float, default=None,
                        help="Zgornja meja dB za uint8 mapping (privzeto: določeno iz treninga).")
    args = parser.parse_args()

    print(f"Branje {args.dataset} …")
    data = np.load(args.dataset, allow_pickle=True)
    X_train = data["X_train"]
    X_val = data["X_val"]
    classes = [str(c) for c in data["move_classes"]]

    if args.vmin_db is None or args.vmax_db is None:
        print("Določam globalni dinamični razpon iz trening podatkov (percentili 1 / 99.5 %) …")
        vmin_db, vmax_db = compute_log_range(X_train)
        print(f"  -> vmin = {vmin_db:.2f} dB, vmax = {vmax_db:.2f} dB")
    else:
        vmin_db, vmax_db = args.vmin_db, args.vmax_db
        print(f"Uporabljam podani razpon: vmin = {vmin_db:.2f} dB, vmax = {vmax_db:.2f} dB")

    print(f"ST-DFT parametri: fs={FS} Hz, nperseg={NPERSEG}, noverlap={NOVERLAP}, "
          f"nfft={NFFT}, window={WINDOW}")

    print(f"\nPretvarjam {len(X_train)} train + {len(X_val)} val oken v spektrograme …")
    Xg_train, Xa_train = build_arrays(X_train, vmin_db, vmax_db)
    Xg_val, Xa_val = build_arrays(X_val, vmin_db, vmax_db)
    print(f"  oblika ene slike: {Xg_train.shape[1:]}  (F, T, 3)")

    np.savez_compressed(
        args.out,
        X_gyro_train=Xg_train, X_accel_train=Xa_train,
        X_gyro_val=Xg_val, X_accel_val=Xa_val,
        y_move_train=data["y_move_train"], y_correct_train=data["y_correct_train"],
        y_move_val=data["y_move_val"], y_correct_val=data["y_correct_val"],
        src_train=data["src_train"], src_val=data["src_val"],
        move_classes=data["move_classes"],
        stdft_fs=np.float32(FS),
        stdft_nperseg=np.int32(NPERSEG),
        stdft_noverlap=np.int32(NOVERLAP),
        stdft_nfft=np.int32(NFFT),
        stdft_window=np.array(WINDOW, dtype=object),
        log_vmin_db=np.float32(vmin_db),
        log_vmax_db=np.float32(vmax_db),
    )
    print(f"Shranjeno: {args.out.resolve()}")

    print(f"\nGeneriram primere spektrogramov v {args.examples_dir} …")
    args.examples_dir.mkdir(parents=True, exist_ok=True)
    y_move_val = data["y_move_val"]
    src_val = data["src_val"]
    y_correct_val = data["y_correct_val"]
    rng = np.random.default_rng(0)
    n_written = 0
    for cls_idx, cls_name in enumerate(classes):
        # izberi vzorce z najmočnejšim |gyro| (najbolj jasen dogodek)
        idxs = np.where(y_move_val == cls_idx)[0]
        if len(idxs) == 0:
            continue
        gyro_peaks = np.array([np.linalg.norm(X_val[i, :, :3], axis=1).max() for i in idxs])
        order = idxs[np.argsort(-gyro_peaks)]
        for k, i in enumerate(order[: args.examples_per_class]):
            out = args.examples_dir / f"{cls_name}_{k+1}.png"
            plot_example(X_val[i], cls_name, int(y_correct_val[i]), str(src_val[i]),
                         vmin_db, vmax_db, out)
            n_written += 1
    print(f"  zapisanih {n_written} PNG slik")

    # primerjava parametrov (kot v zgledu) — sortirano po dolžini segmenta
    print("\nGeneriram primerjavo ST-DFT parametrov …")
    plot_parameter_sweep(X_val, y_move_val, classes, vmin_db, vmax_db,
                         args.examples_dir / "parametri_sweep.png")
    return 0


def plot_parameter_sweep(X_val, y_move_val, classes, vmin_db, vmax_db, out_path: Path) -> None:
    """Reproducira slog iz zgledov: vrstice = nperseg, stolpci = primer iz vsakega razreda."""
    nperseg_options = [16, 24, 32, 48]
    fig, axes = plt.subplots(len(nperseg_options), len(classes),
                             figsize=(3.0 * len(classes), 2.4 * len(nperseg_options)),
                             sharex=True, sharey=True, constrained_layout=True)
    for col, cls_idx in enumerate(range(len(classes))):
        idxs = np.where(y_move_val == cls_idx)[0]
        if len(idxs) == 0:
            continue
        gyro_peaks = np.array([np.linalg.norm(X_val[i, :, :3], axis=1).max() for i in idxs])
        i = idxs[np.argmax(gyro_peaks)]
        for row, nps in enumerate(nperseg_options):
            ax = axes[row, col]
            hop = max(2, nps // 8)
            f, t, S = signal.spectrogram(
                X_val[i, :, 0], fs=FS, window=WINDOW,
                nperseg=nps, noverlap=nps - hop, nfft=max(64, nps * 2),
                mode="magnitude",
            )
            ax.pcolormesh(t, f, 20 * np.log10(S + 1e-8),
                          shading="auto", cmap="magma",
                          vmin=vmin_db, vmax=vmax_db)
            if row == 0:
                ax.set_title(classes[col])
            if col == 0:
                ax.set_ylabel(f"nperseg={nps}\nfrekvenca [Hz]")
            if row == len(nperseg_options) - 1:
                ax.set_xlabel("čas [s]")
    fig.suptitle("Vpliv dolžine segmenta na žiroskop ω_x", fontsize=12)
    fig.savefig(out_path, dpi=130)
    plt.close(fig)


if __name__ == "__main__":
    raise SystemExit(main())
