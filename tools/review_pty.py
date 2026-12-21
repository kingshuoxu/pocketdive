"""Drive only the disposable emulator acceptance fixture through the public CLI."""
import errno
import os
import pty
import select
import subprocess
import sys
import time


def run_review(argv, *, env=None, approve=lambda: None, timeout=75):
    master, slave = pty.openpty()
    try:
        child = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, env=env)
    finally:
        os.close(slave)
    output = bytearray()
    answered = False
    try:
        deadline = time.monotonic() + timeout
        while (remaining := deadline - time.monotonic()) > 0:
            if not select.select([master], [], [], remaining)[0]:
                break
            try:
                data = os.read(master, 65536)
            except OSError as error:
                if error.errno != errno.EIO:
                    raise
                data = b""
            if not data:
                return child.wait(timeout=3), output.decode(errors="replace")
            output.extend(data)
            if not answered and b"apply: " in output:
                approve()
                os.write(master, b"yes\n")
                answered = True
        raise TimeoutError(output.decode(errors="replace"))
    finally:
        os.close(master)
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
