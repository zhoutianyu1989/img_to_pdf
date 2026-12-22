import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image
from pypdf import PdfReader

from converter import convert, EXTENSIONS


def sizes(path):
    with PdfReader(path, strict=True) as pdf:
        return [(round(float(p.mediabox.width) / .75), round(float(p.mediabox.height) / .75))
                for p in pdf.pages]


class ConversionTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "样本.2026"
        self.root.mkdir()
        self.pdf = self.base / "样本.2026.pdf"

    def test_nested_natural_order(self):
        sub = self.root / "空 层" / "旅行" / "北京"
        sub.mkdir(parents=True)
        (self.root / "文字.txt").write_text("skip")
        for n in (1, 10, 2):
            Image.new("RGB", (n * 10, 32), (n, 2, 3)).save(self.root / f"第{n}页.JPG")
        Image.new("RGB", (40, 50)).save(sub / "1.png")
        Image.new("RGB", (50, 60)).save(sub.parent / "1.png")
        r = convert(self.root)
        self.assertEqual((r.folders, r.empty, r.created, r.failed), (4, 1, 3, 0), r)
        self.assertEqual(sizes(self.pdf), [(10, 32), (20, 32), (100, 32)])
        self.assertEqual(sizes(sub.parent / "北京.pdf"), [(40, 50)])
        self.assertEqual(sizes(sub.parent.parent / "旅行.pdf"), [(50, 60)])
        self.assertFalse((self.root / "空 层.pdf").exists())

    def test_empty(self):
        r = convert(self.root)
        self.assertEqual((r.empty, r.pages, r.created), (1, 0, 0))
        self.assertFalse(self.pdf.exists())

    def test_every_format(self):
        for i, ext in enumerate(sorted(EXTENSIONS)):
            Image.new("RGB", (80 + i * 2, 64), (120, i * 10, 10)).save(self.root / f"{i}{ext}")
        r = convert(self.root)
        self.assertEqual((r.created, r.pages, r.notices), (1, len(EXTENSIONS), 0), r)
        self.assertEqual(sizes(self.pdf), [(80 + i * 2, 64) for i in range(len(EXTENSIONS))])

    def test_frame_modes(self):
        for n, ext in enumerate(["tiff", "gif", "webp", "avif"]):
            im = Image.new("RGB", (96, 48), "green")
            im.save(self.root / f"{n}.{ext}", save_all=True,
                    append_images=[Image.new("RGB", (96, 48), "blue")], duration=100)
        for mode, expected in [("first", 4), ("auto", 5), ("all", 8)]:
            with self.subTest(mode=mode):
                r = convert(self.root, "replace", mode)
                self.assertEqual((r.pages, r.notices), (expected, 0), r)
                self.assertEqual(len(sizes(self.pdf)), expected)

    def test_exif_and_alpha(self):
        meta = Image.Exif()
        meta[274] = 6
        Image.new("RGB", (64, 32), "red").save(self.root / "1.jpg", exif=meta)
        Image.new("RGBA", (30, 90), (0, 0, 0, 0)).save(self.root / "2.png")
        r = convert(self.root)
        self.assertEqual(r.notices, 0, r)
        self.assertEqual(sizes(self.pdf), [(32, 64), (30, 90)])
        with PdfReader(self.pdf) as pdf:
            self.assertEqual(pdf.pages[1].images[0].image.getpixel((0, 0)), (255, 255, 255))

    def test_bad_image_keeps_position(self):
        Image.new("RGB", (10, 30)).save(self.root / "1.png")
        (self.root / "2.jpg").write_bytes(b"truncated")
        Image.new("RGB", (10, 80)).save(self.root / "3.png")
        r = convert(self.root)
        self.assertEqual((r.failed, r.warned, r.notices, r.pages), (0, 1, 1, 3), r)
        self.assertIn("第 2 页", r.details[0])
        self.assertEqual(sizes(self.pdf), [(10, 30), (1240, 1754), (10, 80)])

    def test_conflicts(self):
        Image.new("RGB", (70, 60)).save(self.root / "图.png")
        self.pdf.write_bytes(b"old")
        self.assertEqual(convert(self.root).skipped, 1)
        for n in (1, 2):
            self.assertEqual(convert(self.root, "rename").created, 1)
            self.assertTrue((self.base / f"样本.2026 ({n}).pdf").exists())
            self.assertEqual(self.pdf.read_bytes(), b"old")
        self.assertEqual(convert(self.root, "replace").created, 1)
        self.assertEqual(sizes(self.pdf), [(70, 60)])

    def test_write_failure_safe_and_continues(self):
        child = self.root / "子目录"
        child.mkdir()
        for path in (self.root, child):
            Image.new("RGB", (16, 16)).save(path / "1.jpg")
        self.pdf.write_bytes(b"original")
        real = os.replace
        def fail_one(src, dst):
            if dst == self.pdf:
                raise PermissionError("locked")
            real(src, dst)
        with patch("converter.os.replace", side_effect=fail_one):
            r = convert(self.root, "replace")
        self.assertEqual((r.created, r.failed), (1, 1), r)
        self.assertEqual(self.pdf.read_bytes(), b"original")
        self.assertFalse(list(self.base.rglob("*.tmp")))

    def test_validation_failure_safe(self):
        Image.new("RGB", (32, 32)).save(self.root / "1.jpg")
        self.pdf.write_bytes(b"original")
        with patch("converter.PdfReader", side_effect=ValueError("broken")):
            r = convert(self.root, "replace")
        self.assertEqual(r.failed, 1)
        self.assertEqual(self.pdf.read_bytes(), b"original")
        self.assertFalse(list(self.base.rglob("*.tmp")))

    def test_race_during_skip(self):
        Image.new("RGB", (64, 64)).save(self.root / "1.png")
        def concurrent_writer(done, total, label):
            if total and not done:
                self.pdf.write_bytes(b"concurrent")
        r = convert(self.root, progress=concurrent_writer)
        self.assertEqual((r.skipped, r.created), (1, 0), r)
        self.assertEqual(self.pdf.read_bytes(), b"concurrent")
