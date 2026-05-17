#!/usr/bin/env python3
"""Sanity-check the preprocessing + segmentation pipeline.

For a handful of files per subfolder, plots the preprocessed gyro + linear accel
and overlays detected peaks and the 1-second windows that prepare_dataset.py
would emit. Saves a PNG per file so we can scan results quickly.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from prepare_dataset import TARGET_HZ, WINDOW_LEN, detect_peaks, preprocess


def plot_file(npz_path: Path, label: str, out_png: Path) -> None:
    signal = preprocess(npz_path)
    peaks = detect_peaks(signal)
    half = WINDOW_LEN // 2
    t = np.arange(len(signal)) / TARGET_HZ
    gyro_mag = np.linalg.norm(signal[:, :3], axis=1)

    fig, axes = plt.subplots(3, 1, figsize=(12, 7), constrained_layout=True, sharex=True)

    for c, name in enumerate(["gx", "gy", "gz"]):
        axes[0].plot(t, signal[:, c], lw=1.0, label=name)
    axes[0].set_ylabel("gyro [°/s]")
    axes[0].legend(ncol=3, loc="upper right", fontsize=8)

    axes[1].plot(t, gyro_mag, color="black", lw=1.2, label="|gyro|")
    axes[1].set_ylabel("|gyro| [°/s]")
    axes[1].legend(loc="upper right", fontsize=8)

    for c, name in enumerate(["ax", "ay", "az"]):
        axes[2].plot(t, signal[:, 3 + c], lw=1.0, label=name)
    axes[2].set_ylabel("accel HP")
    axes[2].set_xlabel("time [s]")
    axes[2].legend(ncol=3, loc="upper right", fontsize=8)

    for ax in axes:
        for p in peaks:
            ax.axvline(p / TARGET_HZ, color="red", lw=0.8, alpha=0.7)
            ax.axvspan(
                max(0, p - half) / TARGET_HZ,
                min(len(signal), p + half) / TARGET_HZ,
                color="red", alpha=0.08,
            )

    n_kept = sum(1 for p in peaks if p - half >= 0 and p + half <= len(signal))
    fig.suptitle(f"{label}   peaks={len(peaks)}, windows kept={n_kept}", fontsize=11)
    fig.savefig(out_png, dpi=130)
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--out-dir", type=Path, default=Path("segmentation_check"))
    parser.add_argument("--per-folder", type=int, default=3)
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    n_total = 0
    for move_dir in sorted(args.data_root.iterdir()):
        if not move_dir.is_dir():
            continue
        for sub in sorted(move_dir.iterdir()):
            if not sub.is_dir():
                continue
            files = sorted(sub.glob("*.npz"))[: args.per_folder]
            for npz in files:
                label = f"{move_dir.name}/{sub.name}/{npz.name}"
                out = args.out_dir / f"{move_dir.name}__{sub.name}__{npz.stem}.png"
                try:
                    plot_file(npz, label, out)
                    n_total += 1
                except Exception as exc:
                    print(f"FAIL {npz}: {exc}")
    print(f"Wrote {n_total} plots to {args.out_dir.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
