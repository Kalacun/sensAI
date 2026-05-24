#!/usr/bin/env python3
"""Export STFT spectrogram PNGs from decoded .npz IMU recordings under data/."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from scipy.signal import stft

from prepare_dataset import TARGET_HZ, detect_peaks, extract_window, preprocess


@dataclass(frozen=True)
class StftConfig:
    nperseg: int = 64
    noverlap: int = 32
    nfft: int = 128


def channel_stft(signal: np.ndarray, fs: float, cfg: StftConfig) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    f, t, z = stft(signal, fs=fs, nperseg=cfg.nperseg, noverlap=cfg.noverlap, nfft=cfg.nfft, boundary=None)
    return f, t, 20.0 * np.log10(np.abs(z) + 1e-9)


def fit_norm_bounds(windows: list[np.ndarray], fs: float, cfg: StftConfig) -> tuple[float, float]:
    vals = []
    for win in windows:
        for c in range(win.shape[1]):
            _, _, log_mag = channel_stft(win[:, c], fs, cfg)
            vals.append(log_mag.ravel())
    all_vals = np.concatenate(vals)
    return float(np.percentile(all_vals, 1.0)), float(np.percentile(all_vals, 99.0))


def log_mag_to_uint8(log_mag: np.ndarray, lo: float, hi: float) -> np.ndarray:
    scaled = (log_mag - lo) / (hi - lo + 1e-9)
    return (np.clip(scaled, 0.0, 1.0) * 255.0).astype(np.uint8)


def window_to_rgb(window: np.ndarray, channels: tuple[int, int, int], fs: float, cfg: StftConfig,
                  norm_lo: float, norm_hi: float) -> np.ndarray:
    planes = []
    for idx in channels:
        _, _, log_mag = channel_stft(window[:, idx], fs, cfg)
        planes.append(log_mag_to_uint8(log_mag, norm_lo, norm_hi))
    return np.stack(planes, axis=-1)


def collect_windows(npz_path: Path) -> list[np.ndarray]:
    signal = preprocess(npz_path)
    windows = []
    for peak in detect_peaks(signal):
        win = extract_window(signal, peak)
        if win is not None:
            windows.append(win.astype(np.float32))
    return windows


def plot_demo(window: np.ndarray, label: str, out_png: Path, cfg: StftConfig,
              norm_lo: float, norm_hi: float) -> None:
    t = np.arange(len(window)) / TARGET_HZ
    spec_title = f"STFT (nperseg={cfg.nperseg}, overlap={cfg.noverlap}, nfft={cfg.nfft})"
    channel_names = ("gx", "gy", "gz", "ax", "ay", "az")
    colors = ("tab:red", "tab:green", "tab:blue")

    fig, axes = plt.subplots(8, 1, figsize=(10, 16), constrained_layout=True)

    for i, name in enumerate(channel_names[:3]):
        axes[0].plot(t, window[:, i], lw=1.0, color=colors[i], label=name)
    axes[0].set(ylabel="gyro [°/s]")
    axes[0].legend(ncol=3, loc="upper right", fontsize=8)
    axes[0].grid(alpha=0.3)

    im = None
    for row, idx in enumerate(range(3), start=1):
        f, t_stft, log_mag = channel_stft(window[:, idx], TARGET_HZ, cfg)
        spec = log_mag_to_uint8(log_mag, norm_lo, norm_hi)
        im = axes[row].imshow(spec, origin="lower", aspect="auto",
                              extent=[t_stft[0], t_stft[-1], f[0], f[-1]], cmap="magma")
        axes[row].set(ylabel="freq [Hz]", title=f"{channel_names[idx]} — {spec_title}")

    for i, name in enumerate(channel_names[3:]):
        axes[4].plot(t, window[:, 3 + i], lw=1.0, color=colors[i], label=name)
    axes[4].set(ylabel="accel HP")
    axes[4].legend(ncol=3, loc="upper right", fontsize=8)
    axes[4].grid(alpha=0.3)

    for row, idx in enumerate(range(3, 6), start=5):
        f, t_stft, log_mag = channel_stft(window[:, idx], TARGET_HZ, cfg)
        spec = log_mag_to_uint8(log_mag, norm_lo, norm_hi)
        im = axes[row].imshow(spec, origin="lower", aspect="auto",
                              extent=[t_stft[0], t_stft[-1], f[0], f[-1]], cmap="magma")
        axes[row].set(ylabel="freq [Hz]", title=f"{channel_names[idx]} — {spec_title}")

    axes[-1].set_xlabel("time [s]")
    fig.colorbar(im, ax=axes.tolist(), label="normalized magnitude [0–255]", shrink=0.4)
    fig.suptitle(label, fontsize=11)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=130)
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-root", type=Path, default=Path("training/data"))
    parser.add_argument("--out-dir", type=Path, default=Path("spectrograms"))
    parser.add_argument("--demo-dir", type=Path, default=Path("spectrogram_demos"))
    parser.add_argument("--nperseg", type=int, default=64)
    parser.add_argument("--noverlap", type=int, default=32)
    parser.add_argument("--nfft", type=int, default=128)
    parser.add_argument("--max-files", type=int, default=0, help="0 = all files")
    parser.add_argument("--demo", action="store_true")
    args = parser.parse_args()

    cfg = StftConfig(nperseg=args.nperseg, noverlap=args.noverlap, nfft=args.nfft)
    npz_files = sorted(args.data_root.rglob("*.npz"))
    if args.max_files > 0:
        npz_files = npz_files[: args.max_files]
    if not npz_files:
        print(f"No .npz files under {args.data_root.resolve()}")
        return 1

    all_windows: list[np.ndarray] = []
    for p in npz_files:
        try:
            all_windows.extend(collect_windows(p))
        except Exception as exc:
            print(f"  skip {p}: {exc}")
    if not all_windows:
        print("No windows produced.")
        return 1

    norm_lo, norm_hi = fit_norm_bounds(all_windows, TARGET_HZ, cfg)
    print(f"Normalization (log-mag dB): lo={norm_lo:.2f}, hi={norm_hi:.2f}")

    total = 0
    for p in npz_files:
        try:
            windows = collect_windows(p)
            stem = "__".join(p.relative_to(args.data_root).with_suffix("").parts)
            for i, win in enumerate(windows):
                args.out_dir.mkdir(parents=True, exist_ok=True)
                plt.imsave(args.out_dir / f"{stem}__w{i:03d}__gyro.png",
                           window_to_rgb(win, (0, 1, 2), TARGET_HZ, cfg, norm_lo, norm_hi))
                plt.imsave(args.out_dir / f"{stem}__w{i:03d}__accel.png",
                           window_to_rgb(win, (3, 4, 5), TARGET_HZ, cfg, norm_lo, norm_hi))
            if args.demo and windows:
                rel = p.relative_to(args.data_root)
                plot_demo(windows[0], "/".join(rel.parts),
                          args.demo_dir / f"{rel.with_suffix('')}.png", cfg, norm_lo, norm_hi)
            total += len(windows)
        except Exception as exc:
            print(f"  export failed: {p}: {exc}")

    print(f"\nExported {total} windows -> {args.out_dir.resolve()}")
    if args.demo:
        print(f"Demo plots -> {args.demo_dir.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
