"""Directory discovery, image decoding and safe publication of one PDF per folder."""
from __future__ import annotations

from dataclasses import dataclass, field
from io import BytesIO
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from time import monotonic
from typing import Callable

from PIL import Image, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener
from pypdf import PdfReader
from reportlab import rl_config
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfdoc

register_heif_opener()
rl_config.useA85 = False

EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff",
              ".gif", ".heic", ".heif", ".avif"}
CONFLICTS = {"skip": "跳过已有文件", "replace": "覆盖已有文件", "rename": "自动重命名"}
FRAMES = {"auto": "动图取首帧，TIFF 保留全部页", "first": "每个文件只取第一帧或首页",
          "all": "保留所有帧和页面"}
Progress = Callable[[int, int, str], None]


def natural_key(path: Path):
    parts = re.split(r"(\d+)", path.name.casefold())
    return tuple(int(x) if i % 2 else x for i, x in enumerate(parts)), path.name


def reason(exc):
    if isinstance(exc, UnidentifiedImageError):
        return "文件损坏或无法识别图片格式"
    if isinstance(exc, PermissionError):
        return "权限不足或文件被占用"
    if isinstance(exc, FileNotFoundError):
        return "文件或路径不存在"
    if isinstance(exc, Image.DecompressionBombError):
        return "图片像素数超出安全上限"
    return str(exc) or type(exc).__name__


@dataclass
class Report:
    folders: int = 0
    empty: int = 0
    skipped: int = 0
    failed: int = 0
    created: int = 0
    warned: int = 0
    images: int = 0
    pages: int = 0
    notices: int = 0
    seconds: float = 0
    details: list[str] = field(default_factory=list)

    def failure(self, folder, exc):
        self.failed += 1
        self.details.append(f"失败  {folder}\n{reason(exc)}")

    def summary(self):
        return (f"共检查 {self.folders} 个文件夹，生成 {self.created} 份 PDF，其中 "
                f"{self.warned} 份含提示页。\n"
                f"已处理 {self.images} 个图片文件，共 {self.pages} 页，含 {self.notices} 个提示页。\n"
                f"无图片 {self.empty} 个  ·  跳过 {self.skipped} 个  ·  失败 {self.failed} 个"
                f"  ·  用时 {self.seconds:.1f} 秒")


def discover(root, report, progress):
    # Snapshot only file names. Do not descend through junctions or directory links.
    pending, jobs = [root], []
    while pending:
        folder = pending.pop()
        report.folders += 1
        progress(0, 0, f"扫描中  ·  {folder.name}")
        files, children = [], []
        try:
            with os.scandir(folder) as entries:
                for e in entries:
                    path = Path(e.path)
                    if e.is_symlink() or path.is_junction():
                        report.details.append(f"忽略链接  {path}")
                    elif e.is_dir(follow_symlinks=False):
                        children.append(path)
                    elif path.suffix.lower() in EXTENSIONS and e.is_file(follow_symlinks=False):
                        files.append(path)
        except OSError as exc:
            report.failure(folder, exc)
        else:
            if files:
                jobs.append((folder, sorted(files, key=natural_key)))
            else:
                report.empty += 1
        pending.extend(sorted(children, key=natural_key, reverse=True))
    return jobs


def notice(name, page_number):
    """Rasterize the notice using a Windows font so the reader needs no fonts."""
    frame = Image.new("RGB", (1240, 1754), "white")
    draw = ImageDraw.Draw(frame)
    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    font = next((fonts / fn for fn in ("msyh.ttc", "simhei.ttf", "simsun.ttc")
                 if (fonts / fn).is_file()), None)
    def face(size):
        return ImageFont.truetype(str(font), size) if font else ImageFont.load_default(size=size)
    draw.rounded_rectangle((100, 440, 1140, 1314), 32, fill="#f5f7fb")
    draw.rounded_rectangle((170, 534, 245, 546), 6, fill="#d47b16")
    draw.text((170, 594), "图片读取失败" if font else "Image unavailable",
              font=face(60), fill="#172b45")
    draw.text((170, 705), f"第 {page_number} 页" if font else f"Page {page_number}",
              font=face(36), fill="#445871")
    small = face(34)
    lines, line = [], ""
    for char in name:
        if draw.textlength(line + char, font=small) > 900:
            lines.append(line)
            line = ""
        line += char
    lines.append(line)
    if len(lines) > 6:
        lines = lines[:4] + ["...", lines[-1]]
    for i, line in enumerate(lines):
        draw.text((170, 825 + i * 53), line, font=small, fill="#172b45")
    draw.text((170, 1200), "请检查原图，修复后重新转换。" if font else "Check the source file and try again.",
              font=face(32), fill="#445871")
    return frame


def prepare(image):
    # Preserve JPEG data when no pixel transformation is needed.
    if (image.format == "JPEG" and image.mode in ("L", "RGB")
            and image.getexif().get(274, 1) == 1):
        stream = image.fp
        image.load()  # detect truncated data before passing the JPEG through
        stream.seek(0)
        return ImageReader(BytesIO(stream.read())), image.size

    oriented = ImageOps.exif_transpose(image)
    if oriented.has_transparency_data:
        alpha = oriented.convert("RGBA")
        rendered = Image.new("RGB", alpha.size, "white")
        rendered.paste(alpha, mask=alpha.getchannel("A"))
    elif oriented.mode.startswith("I;16"):
        rendered = oriented.convert("I").point(lambda n: n / 257).convert("L")
    else:
        rendered = oriented.convert("L" if oriented.mode == "L" else "RGB")
    return ImageReader(rendered), rendered.size


def frames(path, policy):
    # Unknown page count on a corrupt header means one notice for the whole file.
    try:
        source = path.open("rb")
    except OSError as exc:
        yield None, reason(exc)
        return
    with source:
        try:
            image = Image.open(source)
        except Exception as exc:
            yield None, reason(exc)
            return
        with image:
            try:
                multiple = policy == "all" or (policy == "auto" and image.format == "TIFF")
                indices = range(getattr(image, "n_frames", 1)) if multiple else [0]
            except Exception as exc:
                yield None, reason(exc)
                return
            for index in indices:
                try:
                    image.seek(index)
                    reader, size = prepare(image)
                    data = pdfdoc.PDFImageXObject("Im", reader), size
                    del reader
                except Exception as exc:
                    yield None, f"第 {index + 1} 帧：{reason(exc)}"
                else:
                    yield data, None
                    del data


class ImagePDF:
    """Write ReportLab image objects immediately, retaining only PDF offsets."""
    def __init__(self, stream, title):
        self.stream = stream
        self.doc = pdfdoc.PDFDocument()
        self.offsets = {}
        self.page_ids = []
        stream.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        # Objects 1 and 2 are the catalog and page tree. The page tree is written last.
        self.emit(1, b"<< /Type /Catalog /Pages 2 0 R >>")
        self.emit(3, b"<< /Title " + pdfdoc.PDFString(title).format(self.doc) + b" >>")

    def emit(self, number, content):
        self.offsets[number] = self.stream.tell()
        self.stream.write(b"%d 0 obj\n" % number)
        self.stream.write(content)
        self.stream.write(b"\nendobj\n")

    def add(self, image, width, height):
        # Each page owns a raster, a placement instruction and a page dictionary.
        n = 4 + len(self.page_ids) * 3
        self.emit(n, image.format(self.doc))
        size = b"%.8f 0 0 %.8f" % (width, height)
        content = b"q\n" + size + b" 0 0 cm\n/Im Do\nQ\n"
        self.emit(n + 1, pdfdoc.PDFStream(content=content).format(self.doc))
        self.emit(n + 2, (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.8f %.8f] "
            b"/Resources << /XObject << /Im %d 0 R >> >> /Contents %d 0 R >>"
        ) % (width, height, n, n + 1))
        self.page_ids.append(n + 2)

    def finish(self):
        kids = b" ".join(b"%d 0 R" % n for n in self.page_ids)
        self.emit(2, b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(self.page_ids), kids))
        pos = self.stream.tell()
        if pos >= 10**10:
            raise ValueError("单份 PDF 超过 10 GB，请将图片分到多个文件夹。")
        size = len(self.offsets) + 1
        self.stream.write(b"xref\n0 %d\n0000000000 65535 f \n" % size)
        for n in range(1, size):
            self.stream.write(b"%010d 00000 n \n" % self.offsets[n])
        self.stream.write(b"trailer\n<< /Size %d /Root 1 0 R /Info 3 0 R >>\n"
                          b"startxref\n%d\n%%%%EOF\n" % (size, pos))


def write_pdf(temp, files, policy, tick):
    pdf = ImagePDF(temp, files[0].parent.name)
    warnings = []
    pages = 0
    for i, path in enumerate(files):
        tick(i, path.name)
        for data, error in frames(path, policy):
            pages += 1
            if error:
                warnings.append(f"第 {pages} 页  {path}\n{error}")
                placeholder = notice(path.name, pages)
                data = pdfdoc.PDFImageXObject("Im", ImageReader(placeholder)), placeholder.size
                del placeholder
            picture, (width, height) = data
            # A uniform 96 ppi keeps relative image sizes and aspect ratios intact.
            scale = min(72 / 96, 14400 / max(width, height))
            pdf.add(picture, width * scale, height * scale)
            del picture, data
    pdf.finish()
    temp.flush()
    os.fsync(temp.fileno())
    temp.seek(0)
    with PdfReader(temp, strict=True) as reader:
        if not pages or len(reader.pages) != pages:
            raise ValueError("生成的 PDF 页数校验失败")
    return pages, warnings


def publish(temp, target, conflict):
    if conflict == "replace":
        os.replace(temp, target)
        return target
    # Windows rename fails if a destination appeared while the PDF was being built.
    candidate, number = target, 0
    while True:
        try:
            if os.name == "nt":
                os.rename(temp, candidate)
            else:
                os.link(temp, candidate)
            return candidate
        except FileExistsError:
            if conflict == "skip":
                return None
            number += 1
            candidate = target.with_name(f"{target.stem} ({number}).pdf")


def convert(root: Path, conflict="skip", policy="auto", progress: Progress = lambda *_: None):
    if conflict not in CONFLICTS or policy not in FRAMES:
        raise ValueError("未知的转换选项")
    start = monotonic()
    root = Path(root).resolve(strict=True)
    if not root.is_dir() or not root.name:
        raise ValueError("请选择有上一级目录的文件夹，不能直接选择磁盘根目录。")
    result = Report()
    jobs = discover(root, result, progress)
    total = sum(len(files) for _, files in jobs)
    done = 0
    for folder, files in jobs:
        target = folder.with_name(folder.name + ".pdf")
        try:
            output = None
            if conflict != "skip" or not os.path.lexists(target):
                stream = NamedTemporaryFile(dir=folder.parent, prefix=".imgpdf-", suffix=".tmp",
                                            delete=False)
                temp = Path(stream.name)
                try:
                    with stream:
                        count, issues = write_pdf(stream, files, policy,
                            lambda i, name: progress(done + i, total, f"{folder.name}  /  {name}"))
                    output = publish(temp, target, conflict)
                finally:
                    temp.unlink(missing_ok=True)
            if output is None:
                result.skipped += 1
                result.details.append(f"跳过  {target}\n已存在同名文件")
            else:
                result.created += 1
                result.images += len(files)
                result.pages += count
                if output != target:
                    result.details.append(f"已重命名  {output}")
                if issues:
                    result.warned += 1
                    result.notices += len(issues)
                    result.details.append(f"含提示页  {output}\n" + "\n".join(issues))
        except Exception as exc:
            result.failure(folder, exc)
        done += len(files)
        progress(done, total, folder.name)
    result.seconds = monotonic() - start
    return result
