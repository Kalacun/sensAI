#!/usr/bin/env python3
from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

import numpy as np

SYNC_MARKER = b"\xFF\xFF"
ESCAPE_BYTE = 0xFE

GYRO_ID = 0x01
ACC_ID = 0x02
MAG_ID = 0x03

ARRAY_LAYOUT = {
    GYRO_ID: {"name": "gyro", "scale": 8.75e-3, "sample_hz": 100.0, "fmt": "<hhh"},
    ACC_ID: {"name": "acc", "scale": 9.8e-4, "sample_hz": 25.0, "fmt": "<hhh"},
    MAG_ID: {"name": "mag", "scale": 1.5e-3, "sample_hz": 10.0, "fmt": ">hhh"},
}


def crc16_ansi(data: bytes) -> int:
    crc = 0xFFFF
    for value in data:
        crc ^= value
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def unstuff(data: bytes) -> bytes:
    unstuffed = bytearray()
    index = 0

    while index < len(data):
        value = data[index]
        if value == ESCAPE_BYTE:
            if index + 1 >= len(data):
                raise ValueError("dangling stuffing byte")
            unstuffed.append(ESCAPE_BYTE ^ data[index + 1])
            index += 2
        else:
            unstuffed.append(value)
            index += 1

    return bytes(unstuffed)


def find_packet_starts(stream: bytes) -> list[int]:
    starts = []
    index = 0

    while index < len(stream) - 1:
        if stream[index : index + 2] == SYNC_MARKER:
            starts.append(index)
            index += 2
        else:
            index += 1

    return starts


def sync_positions(stream: bytes) -> list[int]:
    return find_packet_starts(stream)


def iter_raw_packets(stream: bytes):
    starts = find_packet_starts(stream)
    for packet_index, start in enumerate(starts):
        end = starts[packet_index + 1] if packet_index + 1 < len(starts) else len(stream)
        yield stream[start:end]


def decode_packet(raw_packet: bytes) -> tuple[int, dict[int, list[tuple[int, int, int]]]]:
    if len(raw_packet) < 3 or not raw_packet.startswith(SYNC_MARKER):
        raise ValueError("packet too short")

    payload = unstuff(raw_packet[3:])
    if len(payload) < 8:
        raise ValueError("payload too short")

    timestamp = struct.unpack_from("<I", payload, 0)[0]
    chunk_bytes = struct.unpack_from("<H", payload, 4)[0] + 1
    full_size = 4 + 2 + chunk_bytes + 2

    if len(payload) < full_size:
        raise ValueError("payload too short")

    payload = payload[:full_size]
    received_crc = struct.unpack_from("<H", payload, len(payload) - 2)[0]
    computed_crc = crc16_ansi(payload[:-2])
    if received_crc != computed_crc:
        raise ValueError("CRC mismatch")

    chunks = payload[6:-2]
    decoded_chunks: dict[int, list[tuple[int, int, int]]] = {}
    offset = 0

    while offset < len(chunks):
        if len(chunks) - offset < 4:
            raise ValueError("truncated chunk header")

        chunk_id = chunks[offset]
        chunk_size = struct.unpack_from("<H", chunks, offset + 1)[0] + 1
        offset += 4

        if len(chunks) - offset < chunk_size:
            raise ValueError("truncated chunk payload")

        chunk_data = chunks[offset : offset + chunk_size]
        offset += chunk_size

        info = ARRAY_LAYOUT.get(chunk_id)
        if info is None:
            continue

        if chunk_size % 6 != 0:
            raise ValueError(f"chunk {chunk_id:#04x} size is not a multiple of 6")

        samples = list(struct.iter_unpack(info["fmt"], chunk_data))
        decoded_chunks.setdefault(chunk_id, []).extend(samples)

    return timestamp, decoded_chunks


def decode_stream(stream: bytes, strict: bool = False) -> tuple[dict[str, np.ndarray], dict[str, int]]:
    raw_samples = {sensor_id: [] for sensor_id in ARRAY_LAYOUT}
    packet_starts = find_packet_starts(stream)
    meta = {
        "total_packets": len(packet_starts),
        "decoded_packets": 0,
        "skipped_packets": 0,
    }

    if not packet_starts:
        raise ValueError("no sync marker found")

    for raw_packet in iter_raw_packets(stream):
        try:
            _, decoded_chunks = decode_packet(raw_packet)
        except ValueError:
            meta["skipped_packets"] += 1
            if strict:
                raise
            continue

        for chunk_id, samples in decoded_chunks.items():
            raw_samples[chunk_id].extend(samples)
        meta["decoded_packets"] += 1

    arrays: dict[str, np.ndarray] = {}
    for sensor_id, info in ARRAY_LAYOUT.items():
        name = info["name"]
        raw = np.asarray(raw_samples[sensor_id], dtype=np.float64).reshape(-1, 3)
        arrays[f"y_{name}"] = raw * info["scale"]
        arrays[f"t_{name}"] = np.arange(raw.shape[0], dtype=np.float64) / info["sample_hz"]

    return arrays, meta


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Decode STM32F411 logger raw binary streams to .npz arrays."
    )
    parser.add_argument(
        "path",
        type=Path,
        help="Input .bin file OR directory to search recursively for .bin files",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Output .npz path (file mode) or directory (folder mode). "
             "Defaults to writing each .npz next to its .bin source.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Stop on the first malformed packet instead of skipping it.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Re-decode and overwrite existing .npz files.",
    )
    return parser


def decode_one(bin_path: Path, npz_path: Path, strict: bool) -> None:
    arrays, meta = decode_stream(bin_path.read_bytes(), strict=strict)
    if not meta["decoded_packets"]:
        raise ValueError("no valid packets decoded")
    npz_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez(npz_path, **arrays)
    extra = f" (skipped {meta['skipped_packets']})" if meta["skipped_packets"] else ""
    print(
        f"{bin_path} -> {npz_path}  "
        f"[{meta['decoded_packets']}/{meta['total_packets']} pkts{extra}; "
        f"gyro={arrays['y_gyro'].shape[0]}, acc={arrays['y_acc'].shape[0]}, "
        f"mag={arrays['y_mag'].shape[0]}]"
    )


def main() -> int:
    args = build_parser().parse_args()

    if args.path.is_file():
        out = args.output or args.path.with_suffix(".npz")
        if out.is_dir():
            out = out / (args.path.stem + ".npz")
        if out.exists() and not args.overwrite:
            print(f"Skipping (exists): {out}")
            return 0
        decode_one(args.path, out, args.strict)
        return 0

    if not args.path.is_dir():
        print(f"Error: {args.path} is neither a file nor a directory.")
        return 1

    bin_files = sorted(
        p for p in args.path.rglob("*") if p.suffix.lower() == ".bin"
    )
    if not bin_files:
        print(f"No .bin files found under {args.path}")
        return 0

    out_root = args.output
    if out_root is not None:
        out_root.mkdir(parents=True, exist_ok=True)

    ok = fail = skipped = 0
    for bin_path in bin_files:
        if out_root is None:
            npz_path = bin_path.with_suffix(".npz")
        else:
            rel = bin_path.relative_to(args.path)
            npz_path = (out_root / rel).with_suffix(".npz")

        if npz_path.exists() and not args.overwrite:
            skipped += 1
            continue

        try:
            decode_one(bin_path, npz_path, args.strict)
            ok += 1
        except Exception as exc:
            fail += 1
            print(f"FAIL {bin_path}: {exc}")

    print(f"\nDone. decoded={ok}, failed={fail}, already-existed={skipped}, total={len(bin_files)}")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
