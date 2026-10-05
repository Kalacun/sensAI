#!/usr/bin/env python3
"""Builds the training dataset from decoded .npz files in data/.

Reads every <MOVE>/<subfolder>/*.npz under --data-root, preprocesses the raw IMU
streams into a uniform (windows, time, channels) tensor, splits train/val by file,
fits a global per-channel scaler on training data only, and saves everything to
a single dataset.npz file that the training script will consume next.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.signal import butter, find_peaks, sosfiltfilt

TARGET_HZ = 100.0
WINDOW_SECS = 1.0
WINDOW_LEN = int(WINDOW_SECS * TARGET_HZ)
HPF_HZ = 0.5
PEAK_MIN_DIST_SECS = 0.4

MOVE_TO_INDEX = {"JAB": 0, "CROSS": 1, "HOOK": 2, "UPPERCUT": 3}
CORRECTNESS_BY_FOLDER = {"correct": 1, "incorrect": 0}
UNKNOWN_CORRECTNESS = -1


def resample_to_grid(t_src: np.ndarray, y_src: np.ndarray, t_grid: np.ndarray) -> np.ndarray:
    if (t_src.ndim != 1 or y_src.ndim != 2 or len(t_src) != len(y_src)
            or len(t_src) == 0):
        raise ValueError("Expected non-empty, matching sensor times and samples")
    if not (np.isfinite(t_src).all() and np.isfinite(y_src).all()
            and np.isfinite(t_grid).all()) or np.any(np.diff(t_src) <= 0):
        raise ValueError("Sensor samples must be finite and times strictly increasing")
    out = np.empty((t_grid.size, y_src.shape[1]), dtype=np.float64)
    for c in range(y_src.shape[1]):
        out[:, c] = np.interp(t_grid, t_src, y_src[:, c])
    return out


def highpass(signal: np.ndarray, cutoff_hz: float, fs: float, order: int = 4) -> np.ndarray:
    sos = butter(order, cutoff_hz, btype="highpass", fs=fs, output="sos")
    return sosfiltfilt(sos, signal, axis=0)


def estimate_gravity_direction(acc: np.ndarray, gyro: np.ndarray, fs: float, rest_secs: float = 0.3) -> np.ndarray:
    """Find the quietest stretch of gyro and return mean accel there as the gravity vector."""
    win = max(1, int(rest_secs * fs))
    if win >= len(gyro):
        return acc.mean(axis=0)
    gyro_mag = np.linalg.norm(gyro, axis=1)
    rolling = np.convolve(gyro_mag, np.ones(win) / win, mode="valid")
    start = int(np.argmin(rolling))
    return acc[start : start + win].mean(axis=0)


def rotation_to_canonical_down(v: np.ndarray) -> np.ndarray:
    """Rodrigues rotation mapping v onto (0, 0, 1). Fixes pitch+roll; yaw remains free."""
    v = np.asarray(v, dtype=np.float64)
    v = v / (np.linalg.norm(v) + 1e-12)
    target = np.array([0.0, 0.0, 1.0])
    axis = np.cross(v, target)
    s = np.linalg.norm(axis)
    c = float(np.dot(v, target))
    if s < 1e-9:
        return np.eye(3) if c > 0 else np.diag([1.0, -1.0, -1.0])
    axis /= s
    K = np.array([
        [0.0, -axis[2], axis[1]],
        [axis[2], 0.0, -axis[0]],
        [-axis[1], axis[0], 0.0],
    ])
    return np.eye(3) + s * K + (1.0 - c) * (K @ K)


def preprocess(npz_path: Path) -> np.ndarray:
    """Decoded .npz -> (T, 6), using the decoder's gyro and accel scales."""
    with np.load(npz_path) as data:
        return preprocess_arrays(data)


def preprocess_arrays(data) -> np.ndarray:
    """Preprocess a complete decoded recording, before extracting punch windows."""
    t_gyro = data["t_gyro"].astype(np.float64)
    y_gyro = data["y_gyro"].astype(np.float64)
    t_acc = data["t_acc"].astype(np.float64)
    y_acc = data["y_acc"].astype(np.float64)
    if (y_gyro.shape != (len(t_gyro), 3) or y_acc.shape != (len(t_acc), 3)
            or len(t_gyro) == 0 or not np.isfinite(y_gyro).all()
            or np.any(np.diff(t_gyro) <= 0)):
        raise ValueError("Expected non-empty finite 3-axis gyro/accel streams with increasing times")
    acc_on_gyro = resample_to_grid(t_acc, y_acc, t_gyro)
    return preprocess_signals(y_gyro, acc_on_gyro)


def preprocess_signals(y_gyro: np.ndarray, acc_on_gyro: np.ndarray) -> np.ndarray:
    """Shared alignment/filtering for uniformly sampled training and live signals."""

    gravity = estimate_gravity_direction(acc_on_gyro, y_gyro, TARGET_HZ)
    R = rotation_to_canonical_down(gravity)
    gyro_aligned = y_gyro @ R.T
    acc_aligned = acc_on_gyro @ R.T

    # Gyro bias varies a few deg/s between recordings; subtract the recording mean.
    gyro_aligned = gyro_aligned - gyro_aligned.mean(axis=0, keepdims=True)
    # Linear-accel only — HPF kills the residual gravity term that frame-alignment cannot remove
    # (orientation isn't truly constant during a punch, so the gravity vector drifts).
    if len(acc_aligned) > 30:
        acc_linear = highpass(acc_aligned, HPF_HZ, TARGET_HZ)
    else:
        acc_linear = acc_aligned - acc_aligned.mean(axis=0, keepdims=True)

    return np.concatenate([gyro_aligned, acc_linear], axis=1)


def detect_peaks(signal: np.ndarray) -> list[int]:
    """Locate punch peaks via gyro magnitude. Falls back to argmax if find_peaks finds none."""
    gyro_mag = np.linalg.norm(signal[:, :3], axis=1)
    if gyro_mag.size == 0:
        return []
    sd = float(gyro_mag.std())
    mu = float(gyro_mag.mean())
    peaks, _ = find_peaks(
        gyro_mag,
        height=mu + 1.0 * sd,
        prominence=max(1.0 * sd, 1e-3),
        distance=int(PEAK_MIN_DIST_SECS * TARGET_HZ),
    )
    if peaks.size == 0:
        return [int(np.argmax(gyro_mag))]
    return [int(p) for p in peaks]


def extract_window(signal: np.ndarray, peak: int) -> np.ndarray | None:
    half = WINDOW_LEN // 2
    start = peak - half
    end = start + WINDOW_LEN
    if start < 0 or end > len(signal):
        return None
    return signal[start:end]


@dataclass
class Sample:
    window: np.ndarray
    move: int
    correctness: int
    source: str


def labels_from_path(npz_path: Path, data_root: Path) -> tuple[int, int] | None:
    rel = npz_path.relative_to(data_root)
    if len(rel.parts) < 3:
        return None
    move_name, subfolder = rel.parts[0].upper(), rel.parts[1]
    if move_name not in MOVE_TO_INDEX:
        return None
    return MOVE_TO_INDEX[move_name], CORRECTNESS_BY_FOLDER.get(subfolder, UNKNOWN_CORRECTNESS)


def collect_samples(data_root: Path) -> list[Sample]:
    samples: list[Sample] = []
    skipped = 0
    for npz_path in sorted(data_root.rglob("*.npz")):
        labels = labels_from_path(npz_path, data_root)
        if labels is None:
            continue
        move, correctness = labels
        try:
            signal = preprocess(npz_path)
        except Exception as exc:
            print(f"  preprocess failed: {npz_path}: {exc}")
            continue
        peaks = detect_peaks(signal)
        any_window = False
        for peak in peaks:
            window = extract_window(signal, peak)
            if window is None:
                continue
            samples.append(Sample(
                window=window.astype(np.float32),
                move=move,
                correctness=correctness,
                source=str(npz_path.relative_to(data_root)),
            ))
            any_window = True
        if not any_window:
            skipped += 1
    if skipped:
        print(f"  {skipped} files produced no usable windows (peak too close to edge)")
    return samples


def stratified_split_by_file(samples: list[Sample], val_frac: float, seed: int) -> tuple[list[int], list[int]]:
    """Split BY-FILE so windows from one recording never appear in both train and val."""
    if not 0 < val_frac < 1:
        raise ValueError("val_frac must be between 0 and 1 (exclusive)")
    rng = np.random.default_rng(seed)
    by_file: dict[str, list[int]] = {}
    for i, s in enumerate(samples):
        by_file.setdefault(s.source, []).append(i)

    by_stratum: dict[tuple[int, int], list[str]] = {}
    for src, idxs in by_file.items():
        s = samples[idxs[0]]
        by_stratum.setdefault((s.move, s.correctness), []).append(src)

    train_idx: list[int] = []
    val_idx: list[int] = []
    for files in by_stratum.values():
        files = list(files)
        rng.shuffle(files)
        n_val = int(round(len(files) * val_frac)) if len(files) > 1 else 0
        if len(files) > 1:
            n_val = min(len(files) - 1, max(1, n_val))
        for j, src in enumerate(files):
            (val_idx if j < n_val else train_idx).extend(by_file[src])
    return train_idx, val_idx


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--out", type=Path, default=Path("dataset.npz"))
    parser.add_argument("--val-frac", type=float, default=0.2)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    if not 0 < args.val_frac < 1:
        parser.error("--val-frac must be between 0 and 1 (exclusive)")

    print(f"Scanning {args.data_root.resolve()} …")
    samples = collect_samples(args.data_root)
    if not samples:
        print("No samples produced.")
        return 1

    X = np.stack([s.window for s in samples])
    y_move = np.array([s.move for s in samples], dtype=np.int64)
    y_correct = np.array([s.correctness for s in samples], dtype=np.int64)
    sources = np.array([s.source for s in samples])

    train_idx, val_idx = stratified_split_by_file(samples, args.val_frac, args.seed)
    if not train_idx or not val_idx:
        print("Need non-empty training and validation sets; record at least two files per stratum.")
        return 1
    train_idx_arr = np.array(train_idx, dtype=np.int64)
    val_idx_arr = np.array(val_idx, dtype=np.int64)

    X_train = X[train_idx_arr]
    # Per-channel global std fitted on TRAIN ONLY — no val leakage. Means are ~0 already
    # (gyro bias removed, accel high-passed) so we scale by std only.
    scaler_std = X_train.reshape(-1, X_train.shape[-1]).std(axis=0) + 1e-6
    X_scaled = X / scaler_std

    classes = np.array(list(MOVE_TO_INDEX))
    channels = np.array(["gx", "gy", "gz", "ax", "ay", "az"])

    args.out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        args.out,
        X_train=X_scaled[train_idx_arr].astype(np.float32),
        y_move_train=y_move[train_idx_arr],
        y_correct_train=y_correct[train_idx_arr],
        src_train=sources[train_idx_arr],
        X_val=X_scaled[val_idx_arr].astype(np.float32),
        y_move_val=y_move[val_idx_arr],
        y_correct_val=y_correct[val_idx_arr],
        src_val=sources[val_idx_arr],
        move_classes=classes,
        channel_names=channels,
        scaler_std=scaler_std.astype(np.float32),
        target_hz=np.float32(TARGET_HZ),
        window_len=np.int32(WINDOW_LEN),
    )

    print(f"\nSaved {args.out.resolve()}")
    print(f"  shape: {X.shape}  (windows, time, channels)")
    print(f"  train: {len(train_idx_arr)}   val: {len(val_idx_arr)}")
    print("  per-move (train / val):")
    for cls, idx in MOVE_TO_INDEX.items():
        n_tr = int((y_move[train_idx_arr] == idx).sum())
        n_va = int((y_move[val_idx_arr] == idx).sum())
        print(f"    {cls:8s}: {n_tr:4d} / {n_va:4d}")
    print("  correctness labels (train / val):")
    for name, lbl in (("correct", 1), ("incorrect", 0), ("unknown", UNKNOWN_CORRECTNESS)):
        n_tr = int((y_correct[train_idx_arr] == lbl).sum())
        n_va = int((y_correct[val_idx_arr] == lbl).sum())
        print(f"    {name:9s}: {n_tr:4d} / {n_va:4d}")
    print(f"  scaler_std per channel: {np.round(scaler_std, 3).tolist()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
