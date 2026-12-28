"""One serial local Vision helper. No network sockets or on-disk results."""

import atexit
import base64
import json
import socket
import subprocess
import threading
import time


class VisionWorker:
    def __init__(self):
        self.lock = threading.Lock()
        self.process = None
        self.channel = None
        self.last = 0

    def close(self):
        with self.lock:
            self._stop()

    def _stop(self):
        if self.channel:
            self.channel.close()
            self.channel = None
        if self.process:
            if self.process.poll() is None:
                self.process.kill()
            self.process.wait()
            self.process = None

    def read(self, binary, pixels, width, height, timeout):
        deadline = time.monotonic() + timeout
        if not self.lock.acquire(timeout=timeout):
            raise TimeoutError("Vision busy")
        try:
            if (not self.process or self.process.poll() is not None or
                    time.monotonic() - self.last > 20 or self.process.args[0] != str(binary)):
                self._stop()
                self.channel, child = socket.socketpair()
                with child:
                    self.process = subprocess.Popen([str(binary), "--worker"], stdin=child, stdout=child,
                                                    stderr=subprocess.DEVNULL)
            message = f"{width} {height} ".encode() + base64.b64encode(pixels) + b"\n"
            self.channel.settimeout(max(0, deadline - time.monotonic()))
            self.channel.sendall(message)
            data = bytearray()
            while not data.endswith(b"\n"):
                self.channel.settimeout(max(0, deadline - time.monotonic()))
                chunk = self.channel.recv(65536)
                if not chunk or len(data) + len(chunk) > 16 * 1024 * 1024:
                    raise ValueError("Invalid Vision reply")
                data.extend(chunk)
            result = json.loads(data)
            if not isinstance(result, dict) or not isinstance(result.get("lines"), list):
                raise ValueError("Vision recognition failed")
            self.last = time.monotonic()
            return result
        except Exception:
            self._stop()
            raise
        finally:
            self.lock.release()


worker = VisionWorker()
atexit.register(worker.close)
