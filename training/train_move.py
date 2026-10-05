#!/usr/bin/env python3
"""Train one or all move-classifier architectures on dataset.npz.

Outputs per model:
    runs/move_classifier/weights/<name>_best.pt    — best-val-acc checkpoint
    runs/move_classifier/plots/<name>_curves.png   — train/val loss & accuracy
    runs/move_classifier/plots/<name>_confusion.png

Plus comparison plots and metrics.json summarising all runs.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, Dataset

from models import MOVE_MODELS


def rodrigues(axis: np.ndarray, angle: float) -> np.ndarray:
    K = np.array([
        [0.0, -axis[2], axis[1]],
        [axis[2], 0.0, -axis[0]],
        [-axis[1], axis[0], 0.0],
    ])
    return np.eye(3) + np.sin(angle) * K + (1.0 - np.cos(angle)) * (K @ K)


def augment(window: np.ndarray, max_shift: int = 8, noise_sd: float = 0.05,
            rot_prob: float = 0.7, rot_max_rad: float = 0.2,
            scale_prob: float = 0.5, scale_range: tuple = (0.9, 1.1)) -> np.ndarray:
    """Data augmentation applied per-sample at training time.

    1. Time shift: punch may be slightly off-centre in the window (peak detection has jitter).
    2. Gaussian noise: simulates sensor noise variability across recordings.
    3. SO(3) rotation on (gyro, accel) jointly: compensates for the unfixed yaw left
       by the preprocessing's gravity-only frame alignment.
    4. Amplitude scaling: small variation in punch intensity — helps for move classification,
       would be wrong for correctness classification (so it must stay out of that pipeline).
    """
    window = window.copy()

    shift = int(np.random.randint(-max_shift, max_shift + 1))
    if shift != 0:
        window = np.roll(window, shift, axis=0)
        if shift > 0:
            window[:shift] = 0.0
        else:
            window[shift:] = 0.0

    window = window + np.random.normal(0.0, noise_sd, window.shape).astype(np.float32)

    if np.random.rand() < rot_prob:
        axis = np.random.randn(3)
        axis = axis / (np.linalg.norm(axis) + 1e-9)
        angle = float(np.random.uniform(-rot_max_rad, rot_max_rad))
        R = rodrigues(axis, angle).astype(np.float32)
        window[:, :3] = window[:, :3] @ R.T
        window[:, 3:] = window[:, 3:] @ R.T

    if np.random.rand() < scale_prob:
        s = float(np.random.uniform(*scale_range))
        window = window * s

    return window.astype(np.float32)


class WindowDataset(Dataset):
    def __init__(self, X: np.ndarray, y: np.ndarray, augment_fn=None) -> None:
        self.X = X.astype(np.float32)
        self.y = y.astype(np.int64)
        self.augment_fn = augment_fn

    def __len__(self) -> int:
        return len(self.X)

    def __getitem__(self, idx: int):
        x = self.X[idx]
        if self.augment_fn is not None:
            x = self.augment_fn(x)
        return torch.from_numpy(x), int(self.y[idx])


def get_device() -> torch.device:
    if torch.cuda.is_available():
        return torch.device("cuda")
    if torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def count_params(model: nn.Module) -> int:
    return sum(p.numel() for p in model.parameters() if p.requires_grad)


def train_one(name, model, train_loader, val_loader, epochs, lr, device):
    if epochs < 1 or len(train_loader) == 0 or len(val_loader) == 0:
        raise ValueError("Training requires positive epochs and non-empty train/validation loaders")
    model.to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)
    crit = nn.CrossEntropyLoss()
    history = {k: [] for k in ("train_loss", "val_loss", "train_acc", "val_acc", "lr")}
    best_val_acc, best_state = 0.0, None

    for ep in range(epochs):
        model.train()
        tl, tc, tn = 0.0, 0, 0
        for x, y in train_loader:
            x, y = x.to(device), y.to(device)
            opt.zero_grad()
            logits = model(x)
            loss = crit(logits, y)
            loss.backward()
            opt.step()
            tl += loss.item() * y.size(0)
            tc += (logits.argmax(1) == y).sum().item()
            tn += y.size(0)
        sched.step()

        model.eval()
        vl, vc, vn = 0.0, 0, 0
        with torch.no_grad():
            for x, y in val_loader:
                x, y = x.to(device), y.to(device)
                logits = model(x)
                vl += crit(logits, y).item() * y.size(0)
                vc += (logits.argmax(1) == y).sum().item()
                vn += y.size(0)

        history["train_loss"].append(tl / tn)
        history["val_loss"].append(vl / vn)
        history["train_acc"].append(tc / tn)
        history["val_acc"].append(vc / vn)
        history["lr"].append(opt.param_groups[0]["lr"])

        if best_state is None or history["val_acc"][-1] > best_val_acc:
            best_val_acc = history["val_acc"][-1]
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}

        if ep == 0 or (ep + 1) % 10 == 0 or ep == epochs - 1:
            print(f"  [{name}] ep {ep+1:3d}/{epochs}  "
                  f"tr_loss={history['train_loss'][-1]:.3f} "
                  f"val_loss={history['val_loss'][-1]:.3f}  "
                  f"tr_acc={history['train_acc'][-1]:.3f} "
                  f"val_acc={history['val_acc'][-1]:.3f}")
    return history, best_state, best_val_acc


def evaluate(model, val_loader, device, n_classes):
    model.eval()
    ys, ps = [], []
    with torch.no_grad():
        for x, y in val_loader:
            x = x.to(device)
            logits = model(x)
            ps.append(logits.argmax(1).cpu().numpy())
            ys.append(y.numpy())
    y_true = np.concatenate(ys)
    y_pred = np.concatenate(ps)
    cm = np.zeros((n_classes, n_classes), dtype=np.int64)
    for t, p in zip(y_true, y_pred):
        cm[t, p] += 1
    return cm, y_true, y_pred


def plot_history(name, history, out_path):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4), constrained_layout=True)
    epochs = np.arange(1, len(history["train_loss"]) + 1)
    axes[0].plot(epochs, history["train_loss"], label="train")
    axes[0].plot(epochs, history["val_loss"], label="val")
    axes[0].set(xlabel="epoch", ylabel="cross-entropy", title=f"{name} — loss")
    axes[0].legend(); axes[0].grid(alpha=0.3)
    axes[1].plot(epochs, history["train_acc"], label="train")
    axes[1].plot(epochs, history["val_acc"], label="val")
    axes[1].axhline(0.25, color="grey", lw=0.5, ls=":", label="random 4-class")
    axes[1].set(xlabel="epoch", ylabel="accuracy", title=f"{name} — accuracy")
    axes[1].set_ylim(0, 1.0)
    axes[1].legend(); axes[1].grid(alpha=0.3)
    fig.savefig(out_path, dpi=130)
    plt.close(fig)


def plot_confusion(cm, class_names, name, out_path):
    fig, ax = plt.subplots(figsize=(5.5, 4.8), constrained_layout=True)
    norm = cm / cm.sum(axis=1, keepdims=True).clip(min=1)
    ax.imshow(norm, cmap="Blues", vmin=0, vmax=1)
    ax.set_xticks(range(len(class_names)))
    ax.set_yticks(range(len(class_names)))
    ax.set_xticklabels(class_names, rotation=30)
    ax.set_yticklabels(class_names)
    ax.set_xlabel("predicted")
    ax.set_ylabel("true")
    ax.set_title(f"{name} — val confusion (row-normalised)")
    for i in range(len(class_names)):
        for j in range(len(class_names)):
            txt = f"{cm[i, j]}\n{norm[i, j]:.0%}"
            ax.text(j, i, txt, ha="center", va="center",
                    color="white" if norm[i, j] > 0.5 else "black", fontsize=9)
    fig.savefig(out_path, dpi=130)
    plt.close(fig)


def plot_comparison(results, out_path):
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.5), constrained_layout=True)
    for name, r in results.items():
        epochs = np.arange(1, len(r["history"]["val_acc"]) + 1)
        axes[0].plot(epochs, r["history"]["val_acc"],
                     label=f"{name}  (best={r['best_val_acc']:.3f}, {r['params']/1000:.1f}k p)")
        axes[1].plot(epochs, r["history"]["val_loss"], label=name)
    axes[0].set(xlabel="epoch", ylabel="val accuracy", title="Validation accuracy")
    axes[0].axhline(0.25, color="grey", lw=0.5, ls=":")
    axes[0].set_ylim(0, 1.0)
    axes[0].legend(); axes[0].grid(alpha=0.3)
    axes[1].set(xlabel="epoch", ylabel="val cross-entropy", title="Validation loss")
    axes[1].legend(); axes[1].grid(alpha=0.3)
    fig.savefig(out_path, dpi=130)
    plt.close(fig)


def plot_per_class(results, classes, out_path):
    names = list(results.keys())
    x = np.arange(len(classes))
    width = 0.8 / len(names)
    fig, ax = plt.subplots(figsize=(8, 4.5), constrained_layout=True)
    for i, name in enumerate(names):
        accs = [results[name]["per_class_acc"][c] for c in classes]
        ax.bar(x + i * width - 0.4 + width / 2, accs, width, label=name)
    ax.set_xticks(x)
    ax.set_xticklabels(classes)
    ax.set_ylabel("per-class val accuracy")
    ax.set_ylim(0, 1.05)
    ax.set_title("Per-class accuracy by model")
    ax.legend(loc="lower right")
    ax.grid(axis="y", alpha=0.3)
    fig.savefig(out_path, dpi=130)
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset", type=Path, default=Path("dataset.npz"))
    parser.add_argument("--model", default="all", choices=[*MOVE_MODELS, "all"],
                        help="MLP / TinyCNN / DilatedCNN / CRNN / all")
    parser.add_argument("--epochs", type=int, default=80)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--lr", type=float, default=1e-3)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out-dir", type=Path, default=Path("runs/move_classifier"))
    args = parser.parse_args()
    if args.epochs < 1 or args.batch_size < 1 or not np.isfinite(args.lr) or args.lr <= 0:
        parser.error("--epochs, --batch-size and --lr must be positive")

    data = np.load(args.dataset, allow_pickle=True)
    X_train = data["X_train"]
    y_train = data["y_move_train"]
    X_val = data["X_val"]
    y_val = data["y_move_val"]
    classes = [str(c) for c in data["move_classes"]]
    n_classes = len(classes)
    if not len(X_train) or not len(X_val):
        parser.error("Dataset must contain non-empty training and validation sets")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    weights_dir = args.out_dir / "weights"
    plots_dir = args.out_dir / "plots"
    weights_dir.mkdir(parents=True, exist_ok=True)
    plots_dir.mkdir(parents=True, exist_ok=True)

    train_loader = DataLoader(
        WindowDataset(X_train, y_train, augment_fn=augment),
        batch_size=args.batch_size, shuffle=True, drop_last=False,
    )
    val_loader = DataLoader(
        WindowDataset(X_val, y_val, augment_fn=None),
        batch_size=args.batch_size, shuffle=False,
    )

    device = get_device()
    print(f"Device: {device}")
    print(f"Train: {len(X_train)}   Val: {len(X_val)}   Classes: {classes}")

    model_names = list(MOVE_MODELS) if args.model == "all" else [args.model]
    results: dict[str, dict] = {}

    for name in model_names:
        print(f"\n=== {name} ===")
        torch.manual_seed(args.seed)
        np.random.seed(args.seed)
        model = MOVE_MODELS[name](n_classes=n_classes)
        n_params = count_params(model)
        print(f"  params: {n_params:,}")

        t0 = time.time()
        history, best_state, best_val_acc = train_one(
            name, model, train_loader, val_loader, args.epochs, args.lr, device
        )
        dt = time.time() - t0

        model.load_state_dict(best_state)
        model.to(device)
        torch.save(best_state, weights_dir / f"{name}_best.pt")

        cm, y_true, y_pred = evaluate(model, val_loader, device, n_classes)
        per_class_acc = (cm.diagonal() / cm.sum(axis=1).clip(min=1)).tolist()

        plot_history(name, history, plots_dir / f"{name}_curves.png")
        plot_confusion(cm, classes, name, plots_dir / f"{name}_confusion.png")

        results[name] = {
            "params": n_params,
            "train_seconds": dt,
            "best_val_acc": best_val_acc,
            "final_train_acc": history["train_acc"][-1],
            "final_val_acc": history["val_acc"][-1],
            "per_class_acc": dict(zip(classes, per_class_acc)),
            "confusion": cm.tolist(),
            "history": history,
        }
        print(f"  best val_acc={best_val_acc:.3f}  time={dt:.1f}s")

    if len(results) > 1:
        plot_comparison(results, plots_dir / "comparison_val.png")
        plot_per_class(results, classes, plots_dir / "comparison_per_class.png")

    summary = {n: {k: v for k, v in r.items() if k != "history"} for n, r in results.items()}
    with open(args.out_dir / "metrics.json", "w") as f:
        json.dump(summary, f, indent=2)

    print("\n=== Summary ===")
    print(f"{'model':<12} {'params':>10} {'best_val_acc':>14} {'time':>8}")
    for name, r in results.items():
        print(f"{name:<12} {r['params']:>10,} {r['best_val_acc']:>14.3f} {r['train_seconds']:>7.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
