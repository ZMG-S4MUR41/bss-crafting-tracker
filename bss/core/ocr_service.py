"""A long-running Windows OCR worker for the macro: bss_ocr.ps1 -Serve, kept alive between reads.

Starting PowerShell and loading the OCR engine takes seconds; once running, a small crop reads in a
fraction of that. OcrService is callable with a Frame (or an image path) and returns the tracker's OCR
JSON ({"width", "height", "lines": [{"text", "words": [{"t", "x", "y", "w", "h"}]}]}), so it plugs
straight into vision's ctx["ocr"]. It restarts the worker if it dies, and gives up on one read (returns
None) after a timeout instead of hanging the macro.
"""

import json
import os
import queue
import subprocess
import tempfile
import threading
from pathlib import Path

from bss.paths import OCR_SCRIPT


class OcrService:
    def __init__(self, script=None, timeout=10.0, start_timeout=60.0, masks=(), popen=subprocess.Popen):
        self.script = Path(script or OCR_SCRIPT)
        self.timeout, self.start_timeout = timeout, start_timeout
        self.masks = list(masks)
        self._popen = popen
        self._proc = None
        self._lines = None
        self._lock = threading.Lock()
        self._dir = Path(tempfile.mkdtemp(prefix="bss_ocr_serve_"))
        self._n, self._naming = 0, threading.Lock()

    # ------------------------------------------------------------------ worker

    def start(self):
        if self._proc and self._proc.poll() is None:
            return
        if not self.script.exists():
            raise RuntimeError(f"The OCR script is missing: {self.script.name} should be next to bss_tracker.py.")
        flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        # Its masks lie in the temp folder under fixed names: with one folder for all, two workers that read at the same
        # time could each get the other's text
        env = {**os.environ, "TMP": str(self._dir), "TEMP": str(self._dir)}
        self._proc = self._popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(self.script), "-Serve"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=flags, env=env)
        self._lines = queue.Queue()
        threading.Thread(target=self._pump, args=(self._proc, self._lines), daemon=True).start()
        ready = self._read(self.start_timeout)
        if not (isinstance(ready, dict) and ready.get("ready")):
            self.stop()
            raise RuntimeError("The OCR worker didn't start.")

    @staticmethod
    def _pump(proc, lines):
        for raw in proc.stdout:
            lines.put(raw)
        lines.put(None)  # worker ended

    def _read(self, timeout):
        try:
            raw = self._lines.get(timeout=timeout)
        except queue.Empty:
            return None
        if raw is None:
            return None
        text = raw.decode("utf-8", "replace").strip() if isinstance(raw, bytes) else str(raw).strip()
        try:
            return json.loads(text)
        except ValueError:
            return None

    def stop(self):
        proc, self._proc = self._proc, None
        if not proc:
            return
        try:
            proc.stdin.write(b"\n")
            proc.stdin.flush()
            proc.wait(timeout=2)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        for pipe in (proc.stdin, proc.stdout):
            try:
                pipe.close()
            except Exception:
                pass

    close = stop

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()

    # ------------------------------------------------------------------ reading

    def read_path(self, path, masks=None):
        """OCR JSON for an image file, or None if the worker failed or timed out (it is then restarted)."""
        masks = self.masks if masks is None else list(masks)
        req = json.dumps({"image": str(path), "masks": masks}) if masks else str(path)
        with self._lock:
            try:
                self.start()
                self._proc.stdin.write(req.encode("utf-8") + b"\n")
                self._proc.stdin.flush()
            except (OSError, RuntimeError, AttributeError):
                self.stop()
                return None
            result = self._read(self.timeout)
            if result is None:
                self.stop()  # hung or dead: start fresh next time
                return None
        return None if "error" in result else result

    def __call__(self, frame, masks=None):
        """OCR a Frame (vision's ctx["ocr"] calls this with a crop)."""
        if isinstance(frame, (str, Path)):
            return self.read_path(frame, masks)
        from bss.core.capture import write_png
        with self._naming:  # the shop guard reads from a thread of its own: two at once mustn't share a file
            self._n = (self._n + 1) % 8
            path = self._dir / f"crop{self._n}.png"
        write_png(str(path), frame.width, frame.height, frame.bgra)
        return self.read_path(path, masks)
