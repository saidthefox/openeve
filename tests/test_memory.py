"""Reading text off a picture must not keep the picture.

The watcher reads every client window several times every 3 seconds, on one thread that runs for
hours. On macOS each read once kept its whole picture (CGDataProviderCreateWithData with no release
callback: PyObjC can never let the bytes go), 8 MB a read at 1920x1080: 46 GB in an hour on a Mac
with three clients, filling its disk with swap (2026-11-30). This reads the same picture many times
the way the watcher does and checks the program's memory stays put, on Windows and macOS alike."""
import ctypes
import os
import subprocess
import sys
import threading

import pytest
from PIL import Image, ImageDraw

from openeve import platform as plat

REAL = sys.platform in ("win32", "darwin")
READS = 25
ALLOWED_MB = 150        # the leak was ~215 MB over 25 reads; a sound reader keeps 10 to 20 MB on a real machine,
                        # and up to ~110 MB on a build service's virtual one, which gives memory back late


def memory_mb():
    """Memory the program holds now (not its peak)."""
    if sys.platform == "win32":
        from ctypes import wintypes

        class Counters(ctypes.Structure):          # PROCESS_MEMORY_COUNTERS_EX
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                              "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                                              "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage",
                                              "PrivateUsage")]
        c = Counters()
        c.cb = ctypes.sizeof(c)
        k32 = ctypes.WinDLL("kernel32")
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
        assert k32.K32GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
        return c.PrivateUsage / 2**20
    return int(subprocess.run(["ps", "-o", "rss=", "-p", str(os.getpid())],
                              capture_output=True, text=True).stdout) / 1024


@pytest.mark.skipif(not REAL, reason="needs Windows or macOS")
def test_reading_a_window_sized_picture_again_and_again_keeps_no_memory():
    img = Image.new("RGB", (1920, 1080), (10, 12, 16))
    d = ImageDraw.Draw(img)
    for i in range(30):
        d.text((40 + (i % 3) * 600, 30 + i * 32), f"Customs Office (Zaveral {i}) [Armored Division]",
                fill=(235, 235, 235))
    got = {}

    read = getattr(plat.read_lines, "direct", plat.read_lines)     # the reader itself: a remembered reading would not read

    def run():                                     # on a thread of its own, as the watcher is
        try:
            for _ in range(3):                     # the reader loads its models on the first reads
                read(img)
            got["before"] = memory_mb()
            for _ in range(READS):
                read(img)
            got["after"] = memory_mb()
        except Exception as e:
            got["error"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(600)
    if isinstance(got.get("error"), RuntimeError):     # a Windows machine with no reading language installed
        pytest.skip(str(got["error"]))
    if "error" in got:
        raise got["error"]
    grew = got["after"] - got["before"]
    print(f"memory {got['before']:.0f} -> {got['after']:.0f} MB over {READS} reads (+{grew / READS:.1f} MB a read)")
    assert grew < ALLOWED_MB, f"{grew:.0f} MB kept over {READS} reads: each read keeps its picture"
