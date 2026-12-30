"""Reuse only the OCR language model within one isolated trial.

One address space per concurrent lane. No decisions, coordinates or OCR text
are cached. Each request has a hard deadline, including start-up and transfer.
"""
import ctypes as C
import math
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time

_HEADER = struct.Struct("!III")
_LENGTH = struct.Struct("!I")
_MAX_TEXT = 1_000_000
_MAX_PIXELS = 10_000_000


def _receive(sock, size, deadline=None):
    data = bytearray()
    while len(data) < size:
        if deadline is not None:
            sock.settimeout(_remaining(deadline))
        part = sock.recv(min(131072, size-len(data)))
        if not part:
            raise RuntimeError("OCR worker closed before complete response")
        data.extend(part)
    return bytes(data)


def _remaining(deadline):
    seconds = deadline-time.monotonic()
    if seconds <= 0:
        raise TimeoutError
    return seconds


def _size(w, h, mode):
    if min(w,h) < 1 or w*h > _MAX_PIXELS or mode not in (3,6,7,11,13):
        raise ValueError("unexpected OCR geometry or segmentation mode")
    return w*h*3


class Engine:
    def __init__(self, language):
        if language not in ("eng","chi_sim"):
            raise ValueError("unsupported worker language")
        if sys.platform == "darwin":
            prefix = Path(shutil.which("tesseract")).resolve().parents[1]
            directory = prefix / "lib"
            options = sorted(directory.glob("libtesseract.5*.dylib"))
            if not options:
                raise RuntimeError("missing pinned Tesseract 5 library")
            library = str(options[0])
        else:
            library = "libtesseract.so.5"
        lib = C.CDLL(library)
        integer, ptr, text = C.c_int, C.c_void_p, C.c_char_p

        def bind(symbol, result, *args):
            fn = getattr(lib, "Tess"+symbol)
            fn.restype, fn.argtypes = result, args
            return fn

        create = bind("BaseAPICreate", ptr)
        init = bind("BaseAPIInit2", integer, ptr, text, text, integer)
        self.clear = bind("BaseAPIClear", None, ptr)
        self.close = bind("BaseAPIDelete", None, ptr)
        self.psm = bind("BaseAPISetPageSegMode", None, ptr, integer)
        self.image = bind("BaseAPISetImage", None, ptr, text, integer, integer, integer, integer)
        self.recognize = bind("BaseAPIRecognize", integer, ptr, ptr)
        self.result = bind("BaseAPIGetTsvText", ptr, ptr, integer)
        self.release = bind("DeleteText", None, ptr)
        handle = create()
        if not handle:
            raise RuntimeError("missing Tesseract handle")
        # The pinned fast data supports only LSTM. No legacy adaptive classifier.
        if init(handle, os.fsencode(os.environ["TESSDATA_PREFIX"]), language.encode(), 1):
            self.close(handle)
            raise RuntimeError("failed to load Tesseract language")
        self.handle = handle

    def read(self, rgb, w, h, mode):
        if len(rgb) != _size(w,h,mode):
            raise ValueError("invalid frame length")
        api = self.handle
        try:
            self.psm(api, mode)
            self.image(api, rgb, w,h,3,w*3)
            if self.recognize(api,None):
                raise RuntimeError("OCR recognition failed")
            result = self.result(api,0)
            if not result:
                raise RuntimeError("no TSV from Tesseract")
            try:
                return C.string_at(result)
            finally:
                self.release(result)
        finally:
            self.clear(api)


def serve(fd, language):
    with socket.socket(fileno=fd) as channel:
        engine = Engine(language)
        try:
            while True:
                w,h,mode = _HEADER.unpack(_receive(channel, _HEADER.size))
                if (w,h,mode) == (0,0,0):
                    return
                data = _receive(channel, _size(w,h,mode))
                result = engine.read(data,w,h,mode)
                if len(result) > _MAX_TEXT:
                    raise RuntimeError("excessive OCR result")
                channel.sendall(_LENGTH.pack(len(result))+result)
        finally:
            engine.close(engine.handle)


class _Worker:
    def __init__(self, language):
        self.channel, child = socket.socketpair()
        with child:
            try:
                self.process = subprocess.Popen(
                    [sys.executable, "-I", __file__, str(child.fileno()), language],
                    pass_fds=(child.fileno(),), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
            except BaseException:
                self.channel.close()
                raise

    def close(self):
        with self.channel:
            try:
                self.channel.settimeout(.1)
                self.channel.sendall(_HEADER.pack(0,0,0))
                self.process.wait(timeout=.25)
            except (OSError, subprocess.TimeoutExpired):
                self.process.kill()
                self.process.wait()


class Pair:
    """Owned by the single-use Field4 controller. Never share across trials."""
    def __init__(self, language):
        if language not in ("eng","chi_sim"):
            raise ValueError("unsupported OCR language")
        self.language = language
        self.owner = threading.get_ident()
        self.workers = [None,None]
        self.locks = [threading.Lock(),threading.Lock()]
        self.calls = [0,0]
        self.starts = [0,0]

    def read(self, frame, language, psm, timeout):
        w, h = frame.width, frame.height
        mode = 3 if psm is None else psm
        if len(frame.rgb) != _size(w,h,mode) or language != self.language or not math.isfinite(timeout):
            raise ValueError("invalid OCR request")
        slot = int(threading.get_ident()!=self.owner)
        deadline = time.monotonic()+timeout
        with self.locks[slot]:
            self.calls[slot] += 1
            try:
                if self.workers[slot] is None:
                    self.workers[slot] = _Worker(language)
                    self.starts[slot] += 1
                channel = self.workers[slot].channel
                channel.settimeout(_remaining(deadline))
                channel.sendall(_HEADER.pack(w,h,mode)+frame.rgb)
                size, = _LENGTH.unpack(_receive(channel,_LENGTH.size,deadline))
                if size > _MAX_TEXT:
                    raise RuntimeError("oversized OCR message")
                result = _receive(channel,size,deadline)
                _remaining(deadline)
                # Match the CLI's single TSV header row. The C API omits it.
                return b"level\n"+result
            except TimeoutError as exc:
                self._discard(slot)
                raise subprocess.TimeoutExpired(["tesseract","stdin"], timeout) from exc
            except BaseException:
                self._discard(slot)
                raise

    def _discard(self, slot):
        worker, self.workers[slot] = self.workers[slot], None
        if worker is not None:
            worker.close()

    def close(self):
        for slot in range(2):
            with self.locks[slot]:
                self._discard(slot)


if __name__ == "__main__":
    serve(int(sys.argv[1]),sys.argv[2])
