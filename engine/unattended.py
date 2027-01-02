"""Windows unattended audio acquisition. No ML imports."""

import contextlib
import os
import re


@contextlib.contextmanager
def awake():
    reset = None
    if os.name == "nt":
        import ctypes

        fn = ctypes.windll.kernel32.SetThreadExecutionState
        fn.argtypes = [ctypes.c_uint]
        fn.restype = ctypes.c_uint
        if fn(0x80000001):
            reset = fn
            print("下载期间已请求 Windows 保持系统唤醒，可关闭显示器。")
        else:
            print("未能请求系统保持唤醒，请检查电源选项。")
    try:
        yield
    finally:
        if reset:
            reset(0x80000000)


def short_error(ex):
    # Avoid storing signed media URLs.
    return re.sub(r"https?://\S+", "[URL]", str(ex)).strip()[:500] or type(ex).__name__
