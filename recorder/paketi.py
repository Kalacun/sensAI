import numpy as np
import struct
import sys

class Paket:
    def __init__(self, id: int, ts: float, data: np.ndarray):
        self.id = id
        self.ts = ts
        self.data = data

def preberi_pakete(path: str) -> list:
    with open(path, "rb") as f:
        raw = f.read()

    paketi = []
    i = 0

    while i < len(raw) - 1:
        if raw[i] == 0xFF and raw[i+1] == 0xFF:
            j = raw.find(b'\xff\xff', i + 2)
            if j == -1:
                j = len(raw)
            
            packet_raw = raw[i+2 : j]

            try:
                payload = unstuff_bytes(packet_raw[1:])
            except ValueError:
                i = j
                continue
            if len(payload) < 8:
                i = j
                continue
            expected_size = 8 + struct.unpack_from('<H', payload, 4)[0] + 1
            if len(payload) < expected_size:
                i = j
                continue
            payload = payload[:expected_size]

            received_crc = struct.unpack('<H', payload[-2:])[0]
            comp_crc = crc16(payload[:-2])

            if received_crc != comp_crc:
                print(f"CRC failed at {i}")
                i = j
                continue

            timestamp = struct.unpack('<I', payload[0:4])[0] / 1000.0

            chunks_data = payload[6:-2]
            pos = 0
            packet_chunks = []

            while pos < len(chunks_data):
                if pos + 4 > len(chunks_data):
                    packet_chunks = []
                    break

                chunk_id = chunks_data[pos]
                chunk_size = struct.unpack('<H', chunks_data[pos+1:pos+3])[0] + 1
                if pos + 4 + chunk_size > len(chunks_data):
                    packet_chunks = []
                    break
                chunk_data = chunks_data[pos+4 : pos+4+chunk_size]

                packet_chunks.append(Paket(id=chunk_id, ts = timestamp, data = np.frombuffer(chunk_data, dtype=np.uint8)))
                pos += 4 + chunk_size
            paketi.extend(packet_chunks)
            i = j
        else:
            i += 1
    print(f"Paketi dekodirani")
    return paketi


def unstuff_bytes(raw: bytes) -> bytes:
    result = []
    i = 0
    while i < len(raw):
        if raw[i] == 0xFE:
            if i + 1 >= len(raw):
                raise ValueError("dangling stuffing byte")
            result.append(raw[i+1] ^ 0xFE)
            i += 2
        
        else:
            result.append(raw[i])
            i += 1

    return bytes(result)

def crc16(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc

def main(path: str):
    preberi_pakete(path)

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Neveljaven parameter")
        sys.exit(1)

    path = sys.argv[1]
    main(path)
