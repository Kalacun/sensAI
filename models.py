"""Move-classifier architectures.

All models share the same I/O contract: input (B, T=100, C=6) — windows × time × channels
in the order [gx, gy, gz, ax, ay, az]; output logits of shape (B, n_classes).
"""
from __future__ import annotations

import torch
import torch.nn as nn


def _conv_block(c_in: int, c_out: int, k: int, dilation: int = 1, pool: bool = False) -> nn.Sequential:
    """Conv1d → BatchNorm → ReLU (+ optional MaxPool). 'same'-style padding for given kernel/dilation."""
    layers = [
        nn.Conv1d(c_in, c_out, k, padding=(k // 2) * dilation, dilation=dilation),
        nn.BatchNorm1d(c_out),
        nn.ReLU(inplace=True),
    ]
    if pool:
        layers.append(nn.MaxPool1d(2))
    return nn.Sequential(*layers)


class MLP(nn.Module):
    """Baseline. Flattens the window and runs a small fully-connected network.

    No inductive bias for time — establishes the floor that any "real" model must beat.
    Param budget kept similar to the smallest CNN so we compare architecture, not scale.
    """

    def __init__(self, n_classes: int = 4, in_channels: int = 6, time_len: int = 100, hidden: int = 128) -> None:
        super().__init__()
        self.net = nn.Sequential(
            nn.Flatten(),
            nn.Linear(in_channels * time_len, hidden),
            nn.ReLU(inplace=True),
            nn.Dropout(0.3),
            nn.Linear(hidden, hidden // 2),
            nn.ReLU(inplace=True),
            nn.Dropout(0.3),
            nn.Linear(hidden // 2, n_classes),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x)


class TinyCNN(nn.Module):
    """Three 1D-conv blocks with progressive downsampling, then global average pool.

    Kernel sizes 7→5→3 mirror typical practice: a wide first kernel captures the punch
    envelope (~70 ms at 100 Hz), narrower later kernels refine local detail.
    """

    def __init__(self, n_classes: int = 4, in_channels: int = 6) -> None:
        super().__init__()
        self.features = nn.Sequential(
            _conv_block(in_channels, 32, k=7, pool=True),
            _conv_block(32, 64, k=5, pool=True),
            _conv_block(64, 128, k=3),
            nn.AdaptiveAvgPool1d(1),
        )
        self.head = nn.Sequential(nn.Dropout(0.3), nn.Linear(128, n_classes))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = x.transpose(1, 2)
        h = self.features(x).squeeze(-1)
        return self.head(h)


class DilatedCNN(nn.Module):
    """Dilated convolutions: receptive field doubles per block without losing resolution.

    With dilation 1, 2, 4, 8 and kernel 5, the receptive field at the last layer covers
    1 + 4*(1+2+4+8) = 61 samples (~0.6 s) — enough to see the full punch arc
    (windup → impact → return) in one neuron.
    """

    def __init__(self, n_classes: int = 4, in_channels: int = 6) -> None:
        super().__init__()
        self.features = nn.Sequential(
            _conv_block(in_channels, 32, k=5, dilation=1),
            _conv_block(32, 64, k=5, dilation=2),
            _conv_block(64, 96, k=5, dilation=4),
            _conv_block(96, 128, k=5, dilation=8),
            nn.AdaptiveAvgPool1d(1),
        )
        self.head = nn.Sequential(nn.Dropout(0.3), nn.Linear(128, n_classes))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = x.transpose(1, 2)
        h = self.features(x).squeeze(-1)
        return self.head(h)


class CRNN(nn.Module):
    """CNN front-end extracts local features; a bidirectional GRU summarises the sequence.

    Hypothesis: the order of events matters (windup phase, then impact, then return).
    The GRU can model that ordering more naturally than a CNN+GAP that pools all positions.
    """

    def __init__(self, n_classes: int = 4, in_channels: int = 6, hidden: int = 64) -> None:
        super().__init__()
        self.cnn = nn.Sequential(
            _conv_block(in_channels, 32, k=5, pool=True),
            _conv_block(32, 64, k=5, pool=True),
        )
        self.gru = nn.GRU(64, hidden, batch_first=True, bidirectional=True)
        self.head = nn.Sequential(nn.Dropout(0.3), nn.Linear(2 * hidden, n_classes))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = x.transpose(1, 2)
        h = self.cnn(x).transpose(1, 2)
        _, hn = self.gru(h)
        h_fb = torch.cat([hn[0], hn[1]], dim=1)
        return self.head(h_fb)


MOVE_MODELS = {
    "MLP": MLP,
    "TinyCNN": TinyCNN,
    "DilatedCNN": DilatedCNN,
    "CRNN": CRNN,
}
