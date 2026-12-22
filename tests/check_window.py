"""Windows-only GUI launch test scoped to a uniquely named temporary copy."""
import ctypes
from ctypes import wintypes as w
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time
from uuid import uuid4


def check():
    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = w.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    user.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
    user.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
    user.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    with TemporaryDirectory() as temp:
        exe = Path(temp) / f"Test-{uuid4().hex}.exe"
        shutil.copyfile(Path(__file__).resolve().parents[1] / "dist" / "图片批量转PDF.exe", exe)
        startup = subprocess.STARTUPINFO()
        startup.dwFlags = subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = subprocess.SW_HIDE
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "VIRTUAL_ENV", "TCL_", "TK_"))}
        env["PATH"] = os.path.join(env["SYSTEMROOT"], "System32")
        process = subprocess.Popen([str(exe)], cwd=temp, env=env, startupinfo=startup)
        windows = []

        @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        def inspect(hwnd, unused):
            pid = w.DWORD()
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            handle = kernel.OpenProcess(0x1000, False, pid.value)
            if handle:
                try:
                    size = w.DWORD(1024)
                    path = ctypes.create_unicode_buffer(size.value)
                    if kernel.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)) and Path(path.value) == exe:
                        title = ctypes.create_unicode_buffer(256)
                        user.GetWindowTextW(hwnd, title, len(title))
                        if title.value == "图片批量转 PDF":
                            windows.append(hwnd)
                finally:
                    kernel.CloseHandle(handle)
            return True

        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and process.poll() is None:
                user.EnumWindows(inspect, 0)
                if windows:
                    time.sleep(.5)
                    user.PostMessageW(windows[0], 0x0010, 0, 0)
                    break
                time.sleep(.3)
            assert windows and process.wait(timeout=10) == 0, "Packaged window failed to open or close."
            print("Packaged Tk window opened and closed successfully.")
        finally:
            if process.poll() is None:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], check=False)
                process.wait(timeout=10)


if __name__ == "__main__":
    check()
