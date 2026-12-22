"""Build a self-contained Windows x64 executable in dist/."""
import os
from importlib.metadata import distribution
from pathlib import Path
import platform
import sys

from PIL import Image, ImageDraw
from PyInstaller.__main__ import run

ROOT = Path(__file__).resolve().parent
NAME = "图片批量转PDF"


def collect_notices(path):
    parts = []
    for name in ("pillow", "pillow-heif", "reportlab", "pypdf", "charset-normalizer", "pyinstaller"):
        pkg = distribution(name)
        for item in pkg.files or ():
            if ".dist-info/" in str(item) and item.name.upper().startswith(("LICENSE", "COPYING")):
                parts.append(f"{name} {pkg.version} / {item.name}\n\n" + item.read_text(encoding="utf-8"))
    base = Path(sys.base_prefix)
    for item in [base / "LICENSE.txt", *(base / "tcl").glob("*/license.terms")]:
        if item.is_file():
            parts.append(str(item.relative_to(base)) + "\n\n" + item.read_text(encoding="utf-8", errors="replace"))
    path.write_text(("\n\n" + "=" * 72 + "\n\n").join(parts), encoding="utf-8")


def make_icon(path):
    # Original document / landscape glyph, rendered at each Windows icon size.
    icon = Image.new("RGBA", (256, 256))
    d = ImageDraw.Draw(icon)
    d.rounded_rectangle((4, 4, 252, 252), 54, fill="#1760c7")
    d.polygon([(57, 34), (151, 34), (199, 82), (199, 222), (57, 222)], fill="white")
    d.polygon([(151, 34), (151, 82), (199, 82)], fill="#9dc7ff")
    d.ellipse((82, 94, 110, 122), fill="#f7ac32")
    d.polygon([(74, 175), (107, 137), (123, 152), (148, 119), (182, 163),
               (182, 180), (74, 180)], fill="#1760c7")
    d.rounded_rectangle((74, 191, 182, 199), 4, fill="#82b2ef")
    icon.save(path, sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])


if __name__ == "__main__":
    if sys.platform != "win32" or sys.maxsize <= 2**32 or platform.machine().lower() not in ("amd64", "x86_64"):
        sys.exit("请在 Windows 上使用 x64 版 Python 打包。")
    os.chdir(ROOT)
    work = ROOT / "build"
    work.mkdir(exist_ok=True)
    icon = work / "app.ico"
    make_icon(icon)
    notices = ROOT / "THIRD_PARTY.txt"
    collect_notices(notices)
    run(["--noconfirm", "--onefile", "--windowed", "--noupx", "--name", NAME,
         "--add-data", f"{notices};.",
         "--specpath", str(work), "--icon", str(icon), "--add-data", f"{icon};.",
         "--hidden-import=PIL.AvifImagePlugin", "--hidden-import=PIL.WebPImagePlugin",
         "--hidden-import=PIL.TiffImagePlugin", "--collect-all=pillow_heif",
         str(ROOT / "app.py")])
