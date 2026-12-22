"""Optional volume check. Uses generated fixtures only, inside a temporary directory."""
from pathlib import Path
import json
import subprocess
import tempfile

from PIL import Image
from pypdf import PdfReader


def check():
    exe = Path(__file__).resolve().parents[1] / "dist" / "图片批量转PDF.exe"
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        folder = base / "批量"
        folder.mkdir()
        for n in range(300):
            im = Image.new("RGB", (1600, 1200), (n % 256, n // 256, 107))
            im.save(folder / f"图片{n}.jpg", quality=92)
        subprocess.run([exe, "--batch", folder, "--report", base / "结果.json"],
                       check=True, timeout=180)
        stats = json.loads((base / "结果.json").read_text(encoding="utf-8"))
        print(stats)
        assert stats["pages"] == stats["images"] == 300 and not stats["notices"]
        with PdfReader(base / "批量.pdf", strict=True) as pdf:
            assert len(pdf.pages) == 300
            for index in (0, 9, 10, 99, 299):
                image = pdf.pages[index].images[0]
                assert image.data == (folder / f"图片{index}.jpg").read_bytes()


if __name__ == "__main__":
    check()
