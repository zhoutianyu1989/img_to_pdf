"""Minimal Windows UI. Tk widgets are only touched on the main thread."""
import argparse
import ctypes
from dataclasses import asdict
import json
from pathlib import Path
from queue import SimpleQueue
import sys
import threading
from time import monotonic
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinter.scrolledtext import ScrolledText

from converter import CONFLICTS, FRAMES, convert

TITLE = "图片批量转 PDF"
NAVY, MUTED, BLUE, BG = "#172c47", "#586d84", "#1760c7", "#f5f7fb"
FONT = "Microsoft YaHei UI"


class Window:
    def __init__(self, root):
        self.root = root
        root.title(TITLE)
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.scale = root.winfo_fpixels("1i") / 96
        self.px = lambda n: round(n * self.scale)
        px = self.px
        icon = Path(__file__).with_name("app.ico")
        if icon.exists():
            root.iconbitmap(default=str(icon))
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", font=(FONT, 10), background=BG, foreground=NAVY)
        root.option_add("*TCombobox*Listbox.font", (FONT, 10))
        style.configure("TButton", padding=(px(13), px(7)), background="#e3ecfb",
                        foreground=BLUE, borderwidth=0, focuscolor="#92b4ea")
        style.map("TButton", background=[("active", "#d7e6fb")])
        style.configure("Start.TButton", font=(FONT, 11, "bold"), background=BLUE,
                        foreground="white", padding=px(9))
        style.map("Start.TButton", background=[("disabled", "#aabdd6"), ("pressed", "#114797"),
                                              ("active", "#1554b2")], foreground=[("disabled", "white")])
        for name in ("TEntry", "TCombobox"):
            style.configure(name, padding=px(7), bordercolor="#cdd7e5", lightcolor="white",
                            darkcolor="white", fieldbackground="white", arrowsize=px(15))
            style.map(name, fieldbackground=[("readonly", "white")], bordercolor=[("focus", BLUE)],
                      selectforeground=[("readonly", NAVY)], selectbackground=[("readonly", "white")])
        style.configure("Horizontal.TProgressbar", troughcolor="#e0e7f1", background=BLUE,
                        borderwidth=0, lightcolor=BLUE, darkcolor=BLUE, thickness=px(6))
        box = ttk.Frame(root, padding=(px(26), px(22)))
        box.pack(fill="both", expand=True)
        box.columnconfigure(0, weight=1)
        ttk.Label(box, text=TITLE, font=(FONT, 16, "bold")).grid(row=0, column=0, sticky="w")
        ttk.Label(box, text="含所有子文件夹，每个文件夹单独生成一份 PDF。",
                  foreground=MUTED).grid(row=1, column=0, sticky="w", pady=(px(4), px(18)))
        self.path = tk.StringVar()
        self.pathbox = ttk.Entry(box, textvariable=self.path, font=(FONT, 10), width=34)
        self.pathbox.grid(row=2, column=0, sticky="ew", padx=(0, px(9)))
        self.browse = ttk.Button(box, text="选择文件夹", width=10, command=self.choose)
        self.browse.grid(row=2, column=1, sticky="nsew")
        self.options = []
        for row, name, values in [(3, "同名 PDF", CONFLICTS), (5, "动图和多页图片", FRAMES)]:
            ttk.Label(box, text=name).grid(row=row, column=0, sticky="w", pady=(px(14), px(5)))
            combo = ttk.Combobox(box, values=list(values.values()), font=(FONT, 10), state="readonly")
            combo.current(0)
            combo.grid(row=row + 1, column=0, columnspan=2, sticky="ew")
            self.options.append(combo)
        self.start = ttk.Button(box, text="开始转换", style="Start.TButton", command=self.run)
        self.start.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(px(24), px(18)))
        self.bar = ttk.Progressbar(box, maximum=100)
        self.bar.grid(row=8, column=0, columnspan=2, sticky="ew")
        self.status = tk.StringVar(value="请选择起始文件夹")
        ttk.Label(box, textvariable=self.status, foreground=MUTED, width=1).grid(
            row=9, column=0, columnspan=2, sticky="ew", pady=(px(7), 0))
        self.busy = False
        self.events = SimpleQueue()
        root.update_idletasks()
        root.minsize(root.winfo_reqwidth(), root.winfo_reqheight())
        root.resizable(True, False)
        root.bind("<Return>", lambda _: self.run())
        self.browse.focus_set()

    def close(self):
        if self.busy:
            messagebox.showinfo(TITLE, "正在生成 PDF，请在转换结束后关闭窗口。", parent=self.root)
        else:
            self.root.destroy()

    def choose(self):
        value = filedialog.askdirectory(title="选择起始文件夹", mustexist=True, parent=self.root)
        if value:
            self.path.set(str(Path(value)))
            self.pathbox.xview_moveto(1)
            self.status.set("准备就绪")
            self.bar["value"] = 0

    def run(self):
        if self.busy:
            return
        value = self.path.get().strip().strip('"')
        if not value:
            self.choose()
            return
        path = Path(value)
        if not path.is_absolute() or not path.is_dir() or not path.name:
            messagebox.showwarning(TITLE, "请选择有效文件夹，不能直接使用磁盘根目录。", parent=self.root)
            return
        conflict = list(CONFLICTS)[self.options[0].current()]
        policy = list(FRAMES)[self.options[1].current()]
        self.busy = True
        for control in (self.start, self.pathbox, self.browse, *self.options):
            control.state(["disabled"])
        self.bar["value"] = 0
        self.status.set("正在扫描文件夹…")
        threading.Thread(target=self.worker, args=(path, conflict, policy), daemon=True).start()
        self.root.after(60, self.poll)

    def worker(self, path, conflict, policy):
        last = 0
        def progress(done, total, label):
            nonlocal last
            now = monotonic()
            if now - last >= 0.08:
                self.events.put(("progress", (done, total, label)))
                last = now
        try:
            report = convert(path, conflict, policy, progress)
        except Exception as exc:
            self.events.put(("error", str(exc)))
        else:
            self.events.put(("done", report))

    def poll(self):
        while not self.events.empty():
            event, data = self.events.get()
            if event == "progress":
                done, total, name = data
                percent = int(100 * done / total) if total else 0
                self.bar["value"] = percent
                self.status.set(f"{percent}%   ·   {done}/{total}   {name}" if total else name)
                continue
            for control in (self.start, self.pathbox, self.browse, *self.options):
                control.state(["!disabled"])
            self.busy = False
            if event == "error":
                self.status.set("转换中断")
                messagebox.showerror(TITLE, data, parent=self.root)
            else:
                self.bar["value"] = 100
                self.status.set(f"处理结束   ·   生成 {data.created} 份 PDF   ·   失败 {data.failed} 个文件夹")
                self.results(data)
            return
        self.root.after(60, self.poll)

    def results(self, report):
        dialog = tk.Toplevel(self.root, bg=BG)
        dialog.title("转换结果")
        dialog.transient(self.root)
        box = ttk.Frame(dialog, padding=self.px(20))
        box.pack(expand=True, fill="both")
        heading = "处理结束" if report.failed or report.notices else "转换完成"
        if not report.created and not report.failed and not report.skipped:
            heading = "未找到支持的图片"
        ttk.Label(box, text=heading, font=(FONT, 14, "bold")).pack(anchor="w")
        ttk.Label(box, text=report.summary(), justify="left").pack(anchor="w", pady=self.px(12))
        if report.details:
            text = ScrolledText(box, width=62, height=11, wrap="char", relief="flat",
                                font=(FONT, 10), fg=NAVY, padx=self.px(10), pady=self.px(8))
            text.insert("1.0", "\n\n".join(report.details))
            text.configure(state="disabled")
            text.pack(fill="both", expand=True, pady=(0, self.px(14)))
        ttk.Button(box, text="关闭", command=dialog.destroy).pack(anchor="e")
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        dialog.update_idletasks()
        dialog.minsize(dialog.winfo_reqwidth(), dialog.winfo_reqheight())
        dialog.grab_set()
        dialog.focus_set()


def main():
    # The non-interactive path runs the same conversion for repeatable release checks.
    if "--batch" in sys.argv[1:]:
        parser = argparse.ArgumentParser()
        parser.add_argument("--batch", type=Path, required=True)
        parser.add_argument("--report", type=Path, required=True)
        parser.add_argument("--conflict", choices=CONFLICTS, default="skip")
        parser.add_argument("--frames", choices=FRAMES, default="auto")
        args = parser.parse_args()
        with args.report.open("x", encoding="utf-8") as output:
            try:
                result = convert(args.batch, args.conflict, args.frames)
            except Exception as exc:
                json.dump({"error": str(exc)}, output, ensure_ascii=False)
                return 1
            json.dump(asdict(result), output, indent=2, ensure_ascii=False)
            return int(result.failed > 0)
    if sys.platform == "win32":
        ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    Window(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
