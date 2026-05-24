#!/usr/bin/env python3
from __future__ import annotations

import argparse
import struct
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import matplotlib.pyplot as plt
import numpy as np

from decode_logger_data import crc16_ansi, find_packet_starts, unstuff

@dataclass(frozen=True)
class Paket:
    id: int
    ts: float
    data: np.ndarray

@dataclass(frozen=True)
class SensorSpec:
    name: str
    sample_hz: float
    sample_format: str
    scale: float
    title_resolution: str
    ylabel: str

SENSOR_INFO = {
    1: SensorSpec(
        name="Gyroscope",
        sample_hz=100.0,
        sample_format="<hhh",
        scale=8.75e-3,
        title_resolution="8.75e-3 D/s",
        ylabel="rotational speed (degrees per second)",
    ),
    2: SensorSpec(
        name="Accelerometer",
        sample_hz=25.0,
        sample_format="<hhh",
        scale=6.125e-5,
        title_resolution="6.125e-5 g-force",
        ylabel="acceleration (G-force)",
    ),
    3: SensorSpec(
        name="Magnetometer",
        sample_hz=10.0,
        sample_format="<hhh",
        scale=1.5e-3,
        title_resolution="1.5e-3 Gauss",
        ylabel="magnetic field (Gauss)",
    ),
}

def iter_chunks(payload: bytes):
    # Postavitev paketa:
    # [timestamp(4)][chunk_len(2)][chunks...][crc(2)]
    telo = payload[6:-2]
    i = 0
    while i < len(telo):
        remaining = len(telo) - i
        if remaining < 4:
            raise ValueError("truncated chunk header")

        chunk_id = telo[i]
        chunk_size = struct.unpack_from("<H", telo, i + 1)[0] + 1
        i += 4
        if len(telo) - i < chunk_size:
            raise ValueError("truncated chunk payload")

        data = telo[i:i + chunk_size]
        i += chunk_size
        yield chunk_id, data


def dekodiraj_v_pakete(raw_stream: bytes) -> list[Paket]:
    packets: list[Paket] = []
    starts = find_packet_starts(raw_stream)

    for idx, start in enumerate(starts):
        # Ni najlepša rešitev ampak je pregledna
        if idx + 1 < len(starts):
            end = starts[idx + 1]
        else:
            end = len(raw_stream)

        raw_packet = raw_stream[start:end]

        if len(raw_packet) < 3:
            continue

        try:
            payload = unstuff(raw_packet[3:])
        except ValueError:
            # Verjetno pokvarjen paket, zato ga samo preskočimo.
            continue
        if len(payload) < 8:
            continue

        timestamp_ms = struct.unpack_from("<I", payload, 0)[0]
        chunk_bytes = struct.unpack_from("<H", payload, 4)[0] + 1
        expected_size = 4 + 2 + chunk_bytes + 2
        if len(payload) < expected_size:
            continue

        payload = payload[:expected_size]
        recv_crc = struct.unpack_from("<H", payload, len(payload) - 2)[0]
        calc_crc = crc16_ansi(payload[:-2])
        if calc_crc != recv_crc:
            continue

        try:
            for chunk_id, chunk_data in iter_chunks(payload):
                packets.append(
                    Paket(
                        id=chunk_id,
                        ts=timestamp_ms / 1000.0,
                        data=np.frombuffer(chunk_data, dtype=np.uint8).copy(),
                    )
                )
        except ValueError:
            # Če je nekaj čudnega v paketu, ga ignoriramo.
            continue
    return packets


def sestavi_podatke(paketi_in: Iterable[Paket]) -> tuple[float, np.ndarray]:
    paketi = list(paketi_in)

    if not paketi:
        return 0.0, np.empty((0, 3), dtype=np.float64)

    sensor_ids = {p.id for p in paketi}
    if len(sensor_ids) != 1:
        raise ValueError("expected packets from one sensor only")

    sensor_id = sensor_ids.pop()
    spec = SENSOR_INFO.get(sensor_id)

    if spec is None:
        raise ValueError(f"unsupported packet id: {sensor_id}")

    bytes_per_sample = struct.calcsize(spec.sample_format)

    pieces = []
    casi_paketov = []
    vzorci_na_paket = []

    for paket in paketi:
        raw = paket.data.tobytes()

        # To pustim noter, ker je enkrat tukaj že vse padlo.
        if len(raw) % bytes_per_sample != 0:
            continue

        sample_count = len(raw) // bytes_per_sample

        if sample_count == 0:
            continue

        unpacked = list(struct.iter_unpack(spec.sample_format, raw))
        values = np.asarray(unpacked, dtype=np.float64)

        # Pretvorba v dejanske merske vrednosti.
        scaled = values * spec.scale

        pieces.append(scaled)
        casi_paketov.append(paket.ts)
        vzorci_na_paket.append(sample_count)

    if not pieces:
        return 0.0, np.empty((0, 3), dtype=np.float64)

    signal = np.vstack(pieces)

    # Če ni dovolj timing podatkov, vzamemo privzeto frekvenco vzorčenja.
    if len(casi_paketov) < 2:
        return spec.sample_hz, signal

    dt = np.diff(casi_paketov)
    avg_dt = float(np.mean(dt))
    avg_samples = float(np.mean(vzorci_na_paket))

    if avg_dt <= 0:
        estimated_fvz = spec.sample_hz
    else:
        estimated_fvz = avg_samples / avg_dt

    return estimated_fvz, signal


def prikazi_signal(
    signal: np.ndarray,
    naslov: str = "",
    ax=None,
):
    signal = np.asarray(signal, dtype=np.float64)

    if signal.ndim == 1:
        signal = signal.reshape(-1, 1)

    x = np.arange(signal.shape[0], dtype=np.float64)

    if ax is None:
        _, ax = plt.subplots(figsize=(10, 3.5))

    axis_names = ["x", "y", "z"]

    for col in range(min(signal.shape[1], len(axis_names))):
        ax.plot(x, signal[:, col], linewidth=1.6, label=axis_names[col])

    ax.set_title(naslov)
    ax.set_xlabel("sample index")
    if signal.shape[1] > 1:
        ax.legend(loc="lower left")

    return ax

def make_plot_title(spec: SensorSpec) -> str:
    return (
        f"{spec.name}\n"
        f"(configured sampling rate {spec.sample_hz:.0f} Hz, resolution {spec.title_resolution})"
    )

def main() -> int:
    parser = argparse.ArgumentParser(description="Decode and plot DataLogger signals from a directory")
    parser.add_argument("--input-dir", type=Path, default=Path("."), help="Directory containing .BIN files")
    parser.add_argument("--no-show", action="store_true", help="Do not open plot windows interactively")
    args = parser.parse_args()

    if not args.input_dir.is_dir():
        print(f"Error: Directory {args.input_dir} does not exist.")
        return 1

    # Find all .bin or .BIN files in the specified directory
    bin_files = list(args.input_dir.glob("*.BIN")) + list(args.input_dir.glob("*.bin"))
    
    if not bin_files:
        print(f"No .BIN files found in {args.input_dir.resolve()}")
        return 0

    for filepath in bin_files:
        print(f"Processing: {filepath.name}...")
        
        try:
            paketi = dekodiraj_v_pakete(filepath.read_bytes())
        except Exception as e:
            print(f"  -> Error reading/decoding {filepath.name}: {e}")
            continue

        if not paketi:
            print(f"  -> No valid packets decoded. Skipping.")
            continue

        grouped: dict[int, list[Paket]] = defaultdict(list)
        for paket in paketi:
            if paket.id in SENSOR_INFO:
                grouped[paket.id].append(paket)

        results: dict[int, tuple[float, np.ndarray]] = {}
        for sensor_id in (1, 2, 3):
            fvz, signal = sestavi_podatke(grouped[sensor_id])
            results[sensor_id] = (fvz, signal)
            print(
                f"  -> id={sensor_id} {SENSOR_INFO[sensor_id].name}: "
                f"Fvz={fvz:.3f} Hz, samples={signal.shape[0]}"
            )

        fig, axes = plt.subplots(3, 1, figsize=(8, 7.5), constrained_layout=True)

        for row, sensor_id in enumerate((1, 2, 3)):
            spec = SENSOR_INFO[sensor_id]
            fvz, signal = results[sensor_id]
            ax = prikazi_signal(
                signal,
                naslov=f"{make_plot_title(spec)}\nFvz = {fvz:.2f} Hz",
                ax=axes[row],
            )
            ax.set_ylabel(spec.ylabel)

        # Save plot matching the original filename
        output_filename = filepath.with_suffix(".png")
        fig.savefig(output_filename, dpi=160)
        print(f"  -> Saved plot as: {output_filename.name}\n")

        if not args.no_show:
            plt.show()
            
        # Free up memory before the next loop
        plt.close(fig)

    return 0

if __name__ == "__main__":
    raise SystemExit(main())