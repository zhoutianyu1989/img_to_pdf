"""Exercise a copy of the packaged EXE without a Python installation on its PATH."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image
from pillow_heif import register_heif_opener
from pypdf import PdfReader

register_heif_opener()


def check(executable):
    with TemporaryDirectory(prefix="图片转换 验收 ") as folder:
        base = Path(folder)
        app = base / "转换工具.exe"
        shutil.copyfile(executable, app)
        root = base / "相册"
        child = root / "旅行" / "北京"
        child.mkdir(parents=True)
        (root / "空目录").mkdir()
        paths = {}
        for i, ext in enumerate("jpg jpeg png bmp webp tif tiff gif heic heif avif".split()):
            img = Image.new("RGB", (96 + i * 2, 72), (120, 80, i * 15))
            f = root / f"编号{i}.{ext}"
            img.save(f)
            paths[f] = f.read_bytes()
        sub = child.parent
        for ext in ["gif", "tiff"]:
            Image.new("RGB", (100, 80), "red").save(sub / f"动画.{ext}", save_all=True,
                append_images=[Image.new("RGB", (100, 80), "blue")], duration=120)
        (child / "2.jpg").write_bytes(b"broken")
        for i in [1, 10]:
            Image.new("RGB", (80 * i, 80), "green").save(child / f"{i}.png")
        env = {k: v for k, v in os.environ.items()
               if not k.upper().startswith(("PYTHON", "VIRTUAL_ENV", "TCL_", "TK_", "_PYI"))}
        env["PATH"] = os.path.join(env["SYSTEMROOT"], "System32")
        for index, (conflict, mode, pages) in enumerate([
                ("skip", "auto", 17), ("skip", "auto", 0), ("rename", "first", 16),
                ("replace", "all", 18)]):
            report = base / f"report{index}.json"
            process = subprocess.run([app, "--batch", root, "--report", report, "--conflict",
                                      conflict, "--frames", mode], cwd=base, timeout=90, env=env)
            data = json.loads(report.read_text(encoding="utf-8"))
            print(conflict, mode, data)
            assert process.returncode == 0 and not data["failed"], data
            assert data["folders"] == 4 and data["empty"] == 1 and data["pages"] == pages
            if not pages:
                assert data["skipped"] == 3
                continue
            assert data["created"] == 3 and data["notices"] == data["warned"] == 1
            assert data["images"] == 16
            suffix = " (1).pdf" if conflict == "rename" else ".pdf"
            for directory, n in ((root, 11), (sub, pages - 14), (child, 3)):
                pdf = directory.parent / (directory.name + suffix)
                with PdfReader(pdf, strict=True) as reader:
                    assert len(reader.pages) == n
                    if directory == child:
                        assert [int(p.mediabox.width) for p in reader.pages] == [60, 930, 600]
                    if directory == root:
                        assert [float(p.mediabox.width) for p in reader.pages] == [
                            (96 + i * 2) * .75 for i in range(11)]
                    for page in reader.pages:
                        page.images[0].image.load()
        assert all(path.read_bytes() == original for path, original in paths.items())
        assert not list(base.rglob("*.tmp"))
        print("Release checks passed.")


if __name__ == "__main__":
    check(Path(__file__).resolve().parents[1] / "dist" / "图片批量转PDF.exe")
