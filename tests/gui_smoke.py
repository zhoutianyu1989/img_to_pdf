"""Exercise the actual Tk controls and worker on a Windows desktop."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import tkinter as tk
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import Window
from PIL import Image
from pypdf import PdfReader


def check():
    with TemporaryDirectory() as tmp:
        directory = Path(tmp) / "示例"
        directory.mkdir()
        Image.new("RGB", (160, 120)).save(directory / "1.png")
        (directory / "2.png").write_bytes(b"broken")
        root = tk.Tk()
        root.withdraw()
        try:
            ui = Window(root)
            with patch("app.filedialog.askdirectory", return_value=str(directory)):
                ui.browse.invoke()
            assert ui.path.get() == str(directory)
            assert [item.current() for item in ui.options] == [0, 0]
            ui.options[0].current(1)
            ui.options[1].current(2)
            ui.start.invoke()
            assert ui.busy and ui.start.instate(["disabled"])
            deadline = time.monotonic() + 20
            while ui.busy and time.monotonic() < deadline:
                root.update()
                time.sleep(.01)
            root.update()
            assert not ui.busy and ui.start.instate(["!disabled"])
            assert float(ui.bar["value"]) == 100
            dialog, = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
            assert dialog.title() == "转换结果"
            assert "生成 1 份 PDF" in ui.status.get()
            with PdfReader(directory.with_suffix(".pdf")) as pdf:
                assert len(pdf.pages) == 2
            print("Tk controls, worker, progress, result dialog OK", root.minsize(), dialog.minsize())
        finally:
            root.destroy()


if __name__ == "__main__":
    check()
