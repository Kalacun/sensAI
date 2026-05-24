#!/usr/bin/env python3
"""Demo skripta za predobdelavo podatkov: prikaže učinek vsake stopnje.

Iz enega dekodiranega `.npz` datoteke (raw senzorski podatki) zaporedoma uporabi
vse funkcije predobdelave iz `prepare_dataset.py` in shrani figure, na katerih je
jasno vidno, kaj posamezna stopnja stori s signalom.

Pomembno: ta skripta ne spremeni nobene obstoječe datoteke — samo bere `*.npz`
in piše slike v `preprocessing_demo/`. Originalni training loop (`train_move.py`
na podlagi `dataset.npz`) deluje točno tako kot prej.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from scipy import signal as sp_signal

from prepare_dataset import (
    HPF_HZ,
    TARGET_HZ,
    estimate_gravity_direction,
    highpass,
    resample_to_grid,
    rotation_to_canonical_down,
)


def load_raw(npz_path: Path) -> dict:
    """Dekodirani .npz → slovar s časovnimi vektorji in vzorci v originalni
    senzorski frekvenci (gyro 100 Hz, accel 25 Hz, mag 10 Hz)."""
    data = np.load(npz_path)
    return {
        "t_gyro": data["t_gyro"].astype(np.float64),
        "y_gyro": data["y_gyro"].astype(np.float64),
        "t_acc": data["t_acc"].astype(np.float64),
        "y_acc": data["y_acc"].astype(np.float64),
    }


def run_steps(raw: dict) -> list[dict]:
    """Stopenjska aplikacija predobdelave. Vsak element vsebuje stanje signala
    po določenem koraku (in oznako koraka)."""
    t_gyro = raw["t_gyro"]
    gyro = raw["y_gyro"]
    t_acc = raw["t_acc"]
    acc = raw["y_acc"]

    steps: list[dict] = []
    steps.append({
        "label": "0) RAW (dekodirano)",
        "subtitle": f"gyro @ {1/np.median(np.diff(t_gyro)):.0f} Hz, "
                    f"accel @ {1/np.median(np.diff(t_acc)):.0f} Hz",
        "t_g": t_gyro, "g": gyro, "t_a": t_acc, "a": acc,
    })

    # 1) sinhronizacija/prevzorčenje
    acc_on_gyro = resample_to_grid(t_acc, acc, t_gyro)
    steps.append({
        "label": "1) sinhronizacija + prevzorčenje na 100 Hz",
        "subtitle": "linearna interpolacija pospeškomera na časovno mrežo gyro-a",
        "t_g": t_gyro, "g": gyro, "t_a": t_gyro, "a": acc_on_gyro,
    })

    # 2) frame alignment (gravitacija → +z)
    gravity = estimate_gravity_direction(acc_on_gyro, gyro, TARGET_HZ)
    R = rotation_to_canonical_down(gravity)
    gyro_aligned = gyro @ R.T
    acc_aligned = acc_on_gyro @ R.T
    steps.append({
        "label": "2) frame alignment: gravitacija → (0, 0, 1)",
        "subtitle": f"gravitacijski vektor v senzorskem okvirju: "
                    f"({gravity[0]:.2f}, {gravity[1]:.2f}, {gravity[2]:.2f})",
        "t_g": t_gyro, "g": gyro_aligned, "t_a": t_gyro, "a": acc_aligned,
    })

    # 3) čiščenje: gyro bias removal
    gyro_nobias = gyro_aligned - gyro_aligned.mean(axis=0, keepdims=True)
    steps.append({
        "label": "3) čiščenje: odstranitev gyro bias-a",
        "subtitle": f"odštet povprečen offset: "
                    f"({gyro_aligned.mean(0)[0]:.2f}, "
                    f"{gyro_aligned.mean(0)[1]:.2f}, "
                    f"{gyro_aligned.mean(0)[2]:.2f}) °/s",
        "t_g": t_gyro, "g": gyro_nobias, "t_a": t_gyro, "a": acc_aligned,
    })

    # 4) filtriranje: HPF na accel
    acc_hp = highpass(acc_aligned, HPF_HZ, TARGET_HZ)
    steps.append({
        "label": "4) filtriranje: visokoprepustni filter accel @ 0.5 Hz",
        "subtitle": "Butterworth 4. reda, zero-phase (sosfiltfilt) — "
                    "ohrani dinamiko udarca (5–30 Hz), odstrani počasen drift gravitacije",
        "t_g": t_gyro, "g": gyro_nobias, "t_a": t_gyro, "a": acc_hp,
    })

    return steps


def plot_step_by_step(steps: list[dict], title: str, out_path: Path) -> None:
    n = len(steps)
    fig, axes = plt.subplots(n, 2, figsize=(14, 2.3 * n + 0.8),
                             sharex=True, constrained_layout=True)
    for row, s in enumerate(steps):
        ax_g, ax_a = axes[row, 0], axes[row, 1]
        for c, name, color in zip(range(3), ["x", "y", "z"], ["red", "green", "blue"]):
            ax_g.plot(s["t_g"], s["g"][:, c], color=color, lw=0.9, label=f"ω_{name}")
            ax_a.plot(s["t_a"], s["a"][:, c], color=color, lw=0.9, label=f"a_{name}")
        ax_g.set_title(f"{s['label']}  —  žiroskop", fontsize=10, loc="left")
        ax_a.set_title(f"{s['label']}  —  pospeškomer", fontsize=10, loc="left")
        ax_g.set_ylabel("°/s", fontsize=9)
        ax_a.set_ylabel("m/s²-like", fontsize=9)
        ax_g.grid(alpha=0.3)
        ax_a.grid(alpha=0.3)
        if s["subtitle"]:
            ax_g.text(0.01, 0.97, s["subtitle"], transform=ax_g.transAxes,
                      fontsize=7.5, color="grey", verticalalignment="top",
                      bbox=dict(facecolor="white", alpha=0.6, edgecolor="none", pad=2))
        if row == 0:
            ax_g.legend(ncol=3, fontsize=8, loc="upper right")
            ax_a.legend(ncol=3, fontsize=8, loc="upper right")
    axes[-1, 0].set_xlabel("čas [s]")
    axes[-1, 1].set_xlabel("čas [s]")
    fig.suptitle(title, fontsize=12)
    fig.savefig(out_path, dpi=130)
    plt.close(fig)


def plot_before_after(steps: list[dict], out_path: Path) -> None:
    """Direktna primerjava RAW vs končna predobdelava — vsak senzor svoj subplot."""
    raw, final = steps[0], steps[-1]
    fig, axes = plt.subplots(2, 2, figsize=(13, 6.5), constrained_layout=True)

    for col, (state, label) in enumerate([(raw, "PRED predobdelavo (raw)"),
                                          (final, "PO predobdelavi")]):
        ax_g, ax_a = axes[0, col], axes[1, col]
        for c, name, color in zip(range(3), ["x", "y", "z"], ["red", "green", "blue"]):
            ax_g.plot(state["t_g"], state["g"][:, c], color=color, lw=0.9, label=f"ω_{name}")
            ax_a.plot(state["t_a"], state["a"][:, c], color=color, lw=0.9, label=f"a_{name}")
        ax_g.set(title=f"Žiroskop — {label}", xlabel="čas [s]", ylabel="°/s")
        ax_a.set(title=f"Pospeškomer — {label}", xlabel="čas [s]", ylabel="m/s²-like")
        ax_g.grid(alpha=0.3); ax_a.grid(alpha=0.3)
        ax_g.legend(ncol=3, fontsize=8); ax_a.legend(ncol=3, fontsize=8)

    fig.suptitle("Učinek celotne predobdelave — pred / po", fontsize=12)
    fig.savefig(out_path, dpi=130)
    plt.close(fig)


def plot_hpf_spectrum(t_a_before: np.ndarray, a_before: np.ndarray,
                      a_after: np.ndarray, out_path: Path) -> None:
    """Frekvenčna analiza pospeškomera pred / po HPF — Welch PSD."""
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.2), constrained_layout=True, sharey=True)
    for c, name, color in zip(range(3), ["a_x", "a_y", "a_z"], ["red", "green", "blue"]):
        f, P_pre = sp_signal.welch(a_before[:, c], fs=TARGET_HZ, nperseg=128)
        _, P_post = sp_signal.welch(a_after[:, c], fs=TARGET_HZ, nperseg=128)
        axes[0].semilogy(f, P_pre, color=color, lw=1.0, label=name)
        axes[1].semilogy(f, P_post, color=color, lw=1.0, label=name)
    for ax, title in zip(axes, ["pred HPF", "po HPF @ 0.5 Hz"]):
        ax.axvline(HPF_HZ, color="black", lw=0.7, ls=":", alpha=0.7,
                   label=f"cutoff {HPF_HZ} Hz")
        ax.set(title=title, xlabel="frekvenca [Hz]", ylabel="PSD")
        ax.grid(alpha=0.3, which="both")
        ax.legend(fontsize=8)
    fig.suptitle("Učinek HPF na frekvenčni spekter pospeškomera (Welch PSD)", fontsize=12)
    fig.savefig(out_path, dpi=130)
    plt.close(fig)


def plot_amplitude_normalization(scaler_std: np.ndarray, out_path: Path) -> None:
    """Vizualizacija per-channel std skalerja (zadnji korak predobdelave v `prepare_dataset.py`).
    Pripeljemo vse kanale v približno enotno varianco — to je 'normalizacija amplitude'
    med senzorji (gyro vs. accel) in med posnetki."""
    fig, ax = plt.subplots(figsize=(8, 4), constrained_layout=True)
    channels = ["ω_x", "ω_y", "ω_z", "a_x", "a_y", "a_z"]
    colors = ["red", "green", "blue", "red", "green", "blue"]
    bars = ax.bar(channels, scaler_std, color=colors, alpha=0.7,
                  edgecolor="black", linewidth=0.5)
    for bar, val in zip(bars, scaler_std):
        ax.text(bar.get_x() + bar.get_width() / 2, val + max(scaler_std) * 0.02,
                f"{val:.2f}", ha="center", fontsize=9)
    ax.set(ylabel="std (fitan na trenirne podatke)",
           title="Globalni per-channel std skaler\n"
                 "(deljenje s tem vektorjem izenači varianco med kanali — "
                 "'normalizacija amplitude med senzorji')")
    ax.grid(axis="y", alpha=0.3)
    fig.savefig(out_path, dpi=130)
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--source", type=Path,
        default=Path("data/CROSS/correct/20260427_202608_raw.npz"),
        help="Dekodirana .npz datoteka (output decode_logger_data.py)",
    )
    parser.add_argument(
        "--dataset", type=Path, default=Path("dataset.npz"),
        help="Pripravljen dataset (za izpis scaler_std)",
    )
    parser.add_argument("--out-dir", type=Path, default=Path("preprocessing_demo"))
    args = parser.parse_args()

    if not args.source.exists():
        print(f"Vir ne obstaja: {args.source}")
        return 1

    args.out_dir.mkdir(parents=True, exist_ok=True)
    raw = load_raw(args.source)
    steps = run_steps(raw)

    print(f"Korakov v predobdelavi: {len(steps)}")
    for s in steps:
        print(f"  - {s['label']}")

    plot_step_by_step(
        steps, f"Predobdelava korak za korakom — {args.source.name}",
        args.out_dir / "all_steps.png",
    )
    plot_before_after(steps, args.out_dir / "before_after.png")
    plot_hpf_spectrum(
        steps[2]["t_a"], steps[2]["a"], steps[4]["a"],
        args.out_dir / "hpf_spectrum.png",
    )

    if args.dataset.exists():
        data = np.load(args.dataset, allow_pickle=True)
        scaler_std = data["scaler_std"]
        plot_amplitude_normalization(scaler_std, args.out_dir / "amplitude_normalization.png")
        print(f"  + amplitude_normalization.png (scaler_std: {np.round(scaler_std, 2).tolist()})")
    else:
        print(f"(preskočeno: {args.dataset} ne obstaja — najprej poženi prepare_dataset.py)")

    print(f"\nSlike shranjene v {args.out_dir.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
