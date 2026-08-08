#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
线稿转 3D —— 图形界面版。

把 PNG 线稿变成 Blender 的 3D 文件：黑色线条变成 3D 细管，
管上布满一圈小圆球（点），类似 Blender 编辑模式的效果。

运行方式：
  python lineart_gui.py
  或直接运行打包好的 线稿转3D.exe

说明：numpy 和 Pillow 用 pip 安装；Blender 请安装 Blender 本体，
不需要（也不能）用 pip 安装 bpy / mathutils，它们都内置在 Blender 里。

作者：@cnenfan（GitHub）；Bilibili：space.bilibili.com/694371913
警告：AI 参与了本软件绝大多数脚本的编写；软件遵循 GPL 协议。
"""
from __future__ import annotations

import argparse
import queue
import subprocess
import threading
import webbrowser
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, scrolledtext, ttk

from lineart_to_blender import avoid_existing, find_blender, process_lineart

try:
    from PIL import Image, ImageTk
except ImportError:
    Image = None
    ImageTk = None

DEFAULTS = {
    "threshold": "0.5",
    "spacing": "4",
    "max_size": "1800",
    "world_size": "2.0",
    "point_size": "0.006",
    "line_thickness": "0.0015",
    "line_color": "000000",
    "point_color": "FF8800",
    "background_color": "1A1A1A",
}

BACKGROUND_CHOICES = [("自动识别", "auto"), ("透明底", "transparent"), ("白底", "white")]
MODE_CHOICES = [("实体平面", "solid"), ("线条加点", "lines")]


class LineartApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.log_queue = queue.Queue()
        self.converting = False
        self.last_output = None
        self.blender_path = find_blender(None) or ""

        root.title("线稿转 3D")
        root.geometry("640x820")
        root.minsize(580, 740)

        self._build_vars()
        self._build_ui()
        self.root.after(100, self._poll_log)

    # ------------------------------------------------------------------
    # 界面
    # ------------------------------------------------------------------

    def _build_vars(self):
        self.input_var = tk.StringVar()
        self.output_var = tk.StringVar()
        self.blender_var = tk.StringVar(value=self.blender_path)
        self.background_var = tk.StringVar(value="自动识别")
        self.threshold_var = tk.StringVar(value=DEFAULTS["threshold"])
        self.spacing_var = tk.StringVar(value=DEFAULTS["spacing"])
        self.max_size_var = tk.StringVar(value=DEFAULTS["max_size"])
        self.world_size_var = tk.StringVar(value=DEFAULTS["world_size"])
        self.point_size_var = tk.StringVar(value=DEFAULTS["point_size"])
        self.line_thickness_var = tk.StringVar(value=DEFAULTS["line_thickness"])
        self.line_color_var = tk.StringVar(value="#" + DEFAULTS["line_color"])
        self.point_color_var = tk.StringVar(value="#" + DEFAULTS["point_color"])
        self.background_color_var = tk.StringVar(value="#" + DEFAULTS["background_color"])
        self.mode_var = tk.StringVar(value="实体平面")
        self.thickness_var = tk.StringVar(value="0.02")
        self.with_image_var = tk.BooleanVar(value=False)
        self.with_camera_var = tk.BooleanVar(value=False)
        self.with_light_var = tk.BooleanVar(value=False)
        self.debug_var = tk.BooleanVar(value=False)

    def _build_ui(self):
        outer = ttk.Frame(self.root, padding=10)
        outer.pack(fill="both", expand=True)

        # 文件选择
        file_frame = ttk.LabelFrame(outer, text="1. 选择文件", padding=8)
        file_frame.pack(fill="x", pady=(0, 6))
        file_frame.columnconfigure(1, weight=1)
        ttk.Label(file_frame, text="线稿图片：").grid(row=0, column=0, sticky="w")
        ttk.Entry(file_frame, textvariable=self.input_var).grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Button(file_frame, text="浏览…", command=self.browse_input).grid(row=0, column=2)
        ttk.Label(file_frame, text="输出文件：").grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(file_frame, textvariable=self.output_var).grid(row=1, column=1, sticky="ew", padx=6, pady=(6, 0))
        ttk.Button(file_frame, text="浏览…", command=self.browse_output).grid(row=1, column=2, pady=(6, 0))

        # 原图预览
        preview_frame = ttk.LabelFrame(outer, text="原图预览", padding=8)
        preview_frame.pack(fill="x", pady=(0, 6))
        self.preview_label = ttk.Label(preview_frame, text="（选择图片后自动显示）", anchor="center")
        self.preview_label.pack(fill="x")

        # 转换参数
        param_frame = ttk.LabelFrame(outer, text="2. 转换参数", padding=8)
        param_frame.pack(fill="x", pady=(0, 6))
        param_frame.columnconfigure(1, weight=1)
        param_frame.columnconfigure(3, weight=1)

        ttk.Label(param_frame, text="背景类型：").grid(row=0, column=0, sticky="w")
        background_box = ttk.Combobox(
            param_frame,
            textvariable=self.background_var,
            values=[label for label, _ in BACKGROUND_CHOICES],
            state="readonly",
            width=10,
        )
        background_box.grid(row=0, column=1, sticky="w", padx=(0, 16))

        ttk.Label(param_frame, text="线条阈值：").grid(row=0, column=2, sticky="w")
        ttk.Entry(param_frame, textvariable=self.threshold_var, width=10).grid(row=0, column=3, sticky="w")

        ttk.Label(param_frame, text="点间距（越小越密）：").grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(param_frame, textvariable=self.spacing_var, width=10).grid(row=1, column=1, sticky="w", padx=(0, 16), pady=(6, 0))
        ttk.Label(param_frame, text="点的大小：").grid(row=1, column=2, sticky="w", pady=(6, 0))
        ttk.Entry(param_frame, textvariable=self.point_size_var, width=10).grid(row=1, column=3, sticky="w", pady=(6, 0))

        ttk.Label(param_frame, text="线条粗细：").grid(row=2, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(param_frame, textvariable=self.line_thickness_var, width=10).grid(row=2, column=1, sticky="w", padx=(0, 16), pady=(6, 0))
        ttk.Label(param_frame, text="模型大小（米）：").grid(row=2, column=2, sticky="w", pady=(6, 0))
        ttk.Entry(param_frame, textvariable=self.world_size_var, width=10).grid(row=2, column=3, sticky="w", pady=(6, 0))

        ttk.Label(param_frame, text="图片处理上限：").grid(row=3, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(param_frame, textvariable=self.max_size_var, width=10).grid(row=3, column=1, sticky="w", padx=(0, 16), pady=(6, 0))
        ttk.Label(param_frame, text="颜色：").grid(row=3, column=2, sticky="w", pady=(6, 0))
        color_row = ttk.Frame(param_frame)
        color_row.grid(row=3, column=3, sticky="w", pady=(6, 0))
        ttk.Entry(color_row, textvariable=self.line_color_var, width=9).pack(side="left")
        ttk.Button(color_row, text="线条色", command=lambda: self.pick_color(self.line_color_var)).pack(side="left", padx=(4, 0))
        ttk.Entry(color_row, textvariable=self.point_color_var, width=9).pack(side="left", padx=(10, 0))
        ttk.Button(color_row, text="点色", command=lambda: self.pick_color(self.point_color_var)).pack(side="left", padx=(4, 0))

        ttk.Label(param_frame, text="生成模式：").grid(row=4, column=0, sticky="w", pady=(6, 0))
        mode_box = ttk.Combobox(
            param_frame,
            textvariable=self.mode_var,
            values=[label for label, _ in MODE_CHOICES],
            state="readonly",
            width=10,
        )
        mode_box.grid(row=4, column=1, sticky="w", padx=(0, 16), pady=(6, 0))
        ttk.Label(param_frame, text="厚度（米）：").grid(row=4, column=2, sticky="w", pady=(6, 0))
        ttk.Entry(param_frame, textvariable=self.thickness_var, width=10).grid(
            row=4, column=3, sticky="w", pady=(6, 0)
        )

        options_frame = ttk.Frame(param_frame)
        options_frame.grid(row=5, column=0, columnspan=4, sticky="w", pady=(8, 0))
        ttk.Checkbutton(options_frame, text="模型后面放原图对照", variable=self.with_image_var).pack(side="left")
        ttk.Checkbutton(options_frame, text="生成摄像机", variable=self.with_camera_var).pack(side="left", padx=(16, 0))
        ttk.Checkbutton(options_frame, text="生成灯光", variable=self.with_light_var).pack(side="left", padx=(16, 0))
        ttk.Checkbutton(options_frame, text="保留中间文件（调试）", variable=self.debug_var).pack(side="left", padx=(16, 0))
        # Blender 位置
        blender_frame = ttk.LabelFrame(outer, text="3. Blender 程序位置", padding=8)
        blender_frame.pack(fill="x", pady=(0, 6))
        blender_frame.columnconfigure(1, weight=1)
        ttk.Label(blender_frame, text="Blender：").grid(row=0, column=0, sticky="w")
        ttk.Entry(blender_frame, textvariable=self.blender_var).grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Button(blender_frame, text="浏览…", command=self.browse_blender).grid(row=0, column=2)
        ttk.Label(
            blender_frame,
            text="提示：通常装好 Blender 后会自动找到；源代码中的bpy / mathutils 不需要用 pip 安装。",
            foreground="#666666",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(6, 0))

        # 操作按钮
        button_frame = ttk.Frame(outer)
        button_frame.pack(fill="x", pady=(0, 6))
        self.convert_btn = ttk.Button(button_frame, text="开始转换", command=self.start_convert)
        self.convert_btn.pack(side="left", padx=(0, 10))
        self.open_btn = ttk.Button(button_frame, text="用 Blender 打开结果", command=self.open_result, state="disabled")
        self.open_btn.pack(side="left")

        # 日志
        log_frame = ttk.LabelFrame(outer, text="转换日志", padding=8)
        log_frame.pack(fill="both", expand=True)
        self.log_text = scrolledtext.ScrolledText(log_frame, height=10, state="disabled", wrap="word")
        self.log_text.pack(fill="both", expand=True)

        # 作者与协议
        footer_frame = ttk.LabelFrame(outer, text="关于", padding=6)
        footer_frame.pack(fill="x", pady=(6, 0))
        author_row = ttk.Frame(footer_frame)
        author_row.pack(fill="x")
        ttk.Label(author_row, text="GitHub：").pack(side="left")
        github_link = ttk.Label(author_row, text="@cnenfan", foreground="#1a73e8", cursor="hand2")
        github_link.pack(side="left")
        github_link.bind(
            "<Button-1>", lambda _e: webbrowser.open("https://github.com/CNenfan")
        )
        ttk.Label(author_row, text="    Bilibili：").pack(side="left")
        bili_link = ttk.Label(
            author_row, text="space.bilibili.com/694371913", foreground="#1a73e8", cursor="hand2"
        )
        bili_link.pack(side="left")
        bili_link.bind(
            "<Button-1>", lambda _e: webbrowser.open("https://space.bilibili.com/694371913")
        )
        ttk.Label(
            footer_frame,
            text="警告：AI 参与了本软件绝大多数脚本的编写；软件遵循 GPL 协议。",
            foreground="#666666",
        ).pack(fill="x", pady=(4, 0))

    # ------------------------------------------------------------------
    # 文件与预览
    # ------------------------------------------------------------------

    def browse_input(self):
        path = filedialog.askopenfilename(
            title="选择线稿图片",
            filetypes=[("图片文件", "*.png *.jpg *.jpeg *.webp"), ("PNG 图片", "*.png"), ("所有文件", "*.*")],
        )
        if not path:
            return
        self.input_var.set(path)
        if not self.output_var.get().strip():
            self.output_var.set(str(avoid_existing(Path(path).with_suffix(".blend"))))
        self.show_preview(path)

    def browse_output(self):
        path = filedialog.asksaveasfilename(
            title="保存为",
            defaultextension=".blend",
            filetypes=[("Blender 文件", "*.blend")],
        )
        if path:
            self.output_var.set(path)

    def browse_blender(self):
        path = filedialog.askopenfilename(
            title="选择 Blender 程序",
            filetypes=[("Blender", "blender.exe blender-launcher.exe"), ("所有文件", "*.*")],
        )
        if path:
            self.blender_var.set(path)

    def show_preview(self, path: str):
        if ImageTk is None:
            return
        try:
            image = Image.open(path)
            image.thumbnail((280, 280))
            photo = ImageTk.PhotoImage(image)
            self.preview_label.config(image=photo, text="")
            self.preview_label.image = photo
        except Exception:
            pass

    def pick_color(self, var: tk.StringVar):
        try:
            current = var.get().strip().lstrip("#")
            initial = tuple(int(current[i:i + 2], 16) for i in (0, 2, 4)) if len(current) == 6 else (0, 0, 0)
        except ValueError:
            initial = (0, 0, 0)
        result = colorchooser.askcolor(color=initial, title="选择颜色", parent=self.root)
        if result and result[0]:
            var.set("#{:02X}{:02X}{:02X}".format(*[int(c) for c in result[0]]))

    # ------------------------------------------------------------------
    # 转换
    # ------------------------------------------------------------------

    def _as_float(self, var: tk.StringVar, name: str) -> float:
        try:
            return float(var.get())
        except ValueError:
            raise ValueError(f"{name} 需要填写数字")

    def _as_int(self, var: tk.StringVar, name: str) -> int:
        try:
            return int(var.get())
        except ValueError:
            raise ValueError(f"{name} 需要填写整数")

    def start_convert(self):
        if self.converting:
            return
        input_path = self.input_var.get().strip()
        if not input_path or not Path(input_path).is_file():
            messagebox.showwarning("提示", "请先选择一张线稿图片", parent=self.root)
            return
        blender = self.blender_var.get().strip()
        if not blender:
            messagebox.showwarning("提示", "请填写 Blender 程序的位置", parent=self.root)
            return
        try:
            background_map = dict(BACKGROUND_CHOICES)
            args = argparse.Namespace(
                input=input_path,
                output=self.output_var.get().strip() or None,
                background=background_map[self.background_var.get()],
                mode=dict(MODE_CHOICES)[self.mode_var.get()],
                thickness=self._as_float(self.thickness_var, "厚度"),
                threshold=self._as_float(self.threshold_var, "线条阈值"),
                spacing=max(1, self._as_int(self.spacing_var, "点间距")),
                max_size=self._as_int(self.max_size_var, "图片处理上限"),
                world_size=self._as_float(self.world_size_var, "模型大小"),
                point_size=self._as_float(self.point_size_var, "点的大小"),
                line_thickness=self._as_float(self.line_thickness_var, "线条粗细"),
                line_color=self.line_color_var.get().strip().lstrip("#"),
                point_color=self.point_color_var.get().strip().lstrip("#"),
                background_color=self.background_color_var.get().strip().lstrip("#"),
                blender_path=blender,
                with_image=bool(self.with_image_var.get()),
                with_camera=bool(self.with_camera_var.get()),
                with_light=bool(self.with_light_var.get()),
                no_blender=False,
                debug=bool(self.debug_var.get()),
            )
        except ValueError as exc:
            messagebox.showwarning("提示", str(exc), parent=self.root)
            return

        self.converting = True
        self.convert_btn.config(state="disabled")
        self.open_btn.config(state="disabled")
        self._log("开始转换……")
        worker = threading.Thread(target=self._worker, args=(args,), daemon=True)
        worker.start()

    def _worker(self, args):
        try:
            output = process_lineart(args, log=self._log)
            self.log_queue.put(("done", str(output)))
        except SystemExit as exc:
            self.log_queue.put(("error", str(exc)))
        except Exception as exc:
            self.log_queue.put(("error", f"出错了：{exc}"))

    # ------------------------------------------------------------------
    # 日志与结果
    # ------------------------------------------------------------------

    def _log(self, message: str):
        self.log_queue.put(("text", str(message)))

    def _append_log(self, message: str):
        self.log_text.config(state="normal")
        self.log_text.insert("end", message + "\n")
        self.log_text.see("end")
        self.log_text.config(state="disabled")

    def _poll_log(self):
        try:
            while True:
                kind, message = self.log_queue.get_nowait()
                if kind == "text":
                    self._append_log(message)
                elif kind == "error":
                    self._append_log("出错了：" + message)
                    self.converting = False
                    self.convert_btn.config(state="normal")
                    messagebox.showerror("出错了", message, parent=self.root)
                elif kind == "done":
                    self._append_log("完成！文件已保存")
                    self.converting = False
                    self.convert_btn.config(state="normal")
                    self.last_output = message
                    self.open_btn.config(state="normal")
        except queue.Empty:
            pass
        self.root.after(100, self._poll_log)

    def open_result(self):
        if not self.last_output:
            return
        blender = self.blender_var.get().strip()
        if not blender:
            messagebox.showwarning("提示", "请先填写 Blender 的位置", parent=self.root)
            return
        try:
            subprocess.Popen([blender, self.last_output])
        except OSError as exc:
            messagebox.showerror("无法打开", f"无法启动 Blender：{exc}", parent=self.root)


def main():
    root = tk.Tk()
    LineartApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
