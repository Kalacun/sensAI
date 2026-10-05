import logging
import queue
import threading

import serial


class SerialReader:
    def __init__(self, port: str = "/dev/ttyACM0", baudrate: int = 115200):
        self.port = port
        self.baudrate = baudrate
        self.serial = None
        self.thread = None
        self.running = False
        self.data_queue = queue.Queue()
        self.bytes_received = 0
        self.error = None

    def start(self):
        self.serial = serial.Serial(self.port, self.baudrate, timeout=0.1)
        try:
            self.serial.reset_input_buffer()
        except (serial.SerialException, OSError):
            self.serial.close()
            raise
        self.running = True
        self.bytes_received = 0
        self.error = None
        self.thread = threading.Thread(target=self._read_loop, daemon=True)
        self.thread.start()

    def _read_loop(self):
        buffer = bytearray()
        sync = b"\xff\xff"
        try:
            while self.running:
                # A blocking read avoids spinning a CPU core while the port is idle.
                data = self.serial.read(self.serial.in_waiting or 1)
                buffer.extend(data)
                self.bytes_received += len(data)
                while True:
                    start = buffer.find(sync)
                    if start == -1:
                        buffer = buffer[-1:]  # preserve a split sync marker
                        break
                    del buffer[:start]
                    end = buffer.find(sync, 2)
                    if end == -1:
                        break
                    self.data_queue.put(bytes(buffer[2:end]))
                    del buffer[:end]
        except (serial.SerialException, OSError) as exc:
            self.error = str(exc)
            logging.getLogger(__name__).error("Serial recording stopped: %s", exc)
        finally:
            # A recording need not end with a second marker. Keep the last packet,
            # including any truncated bytes, for the offline decoder to validate.
            if buffer.startswith(sync) and len(buffer) > 2:
                self.data_queue.put(bytes(buffer[2:]))
            self.running = False
            self.serial.close()

    def stop(self):
        self.running = False
        if self.thread:
            self.thread.join()  # read timeout is 0.1 s; finish before closing the file

    def get_all(self):
        packets = []
        while True:
            try:
                packets.append(self.data_queue.get_nowait())
            except queue.Empty:
                return packets
