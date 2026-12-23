"""小狗剪辑 GUI：素材区 + 预览 + 多轨时间线（tkinter，深色主题）。

诚实说明：预览是抽帧静态预览（拖动播放头看画面），不是实时播放；
渲染走 ffmpeg。真机桌面未验证（开发机用 Xvfb 离屏截图检查）。
"""
from __future__ import annotations

import json
import os
import subprocess
import queue
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import __version__, core, genvideo

BG = "#1e1e24"
PANEL = "#2a2a33"
FG = "#f0f0f0"
ACCENT = "#ffb020"
TRACK_COLORS = {"video": "#3d7bd9", "overlay": "#d96a3d", "audio": "#3fae6a", "text": "#c95fd9",
                "subtitle": "#d9a03d"}


def clip_starts(proj: dict) -> list[tuple[dict, float]]:
    starts, cursor = [], 0.0
    for i, clip in enumerate(core.main_clips(proj)):
        if i > 0:
            cursor -= float((clip.get("transition") or {}).get("duration", 0) or 0)
        starts.append((clip, cursor))
        cursor += core.clip_duration(clip)
    return starts


class PuppyCutApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title(f"小狗剪辑 puppy-cut v{__version__}")
        root.geometry("1180x900")
        root.configure(bg=BG)
        self.editor = core.Editor(core.new_project())
        self.selected_id: str | None = None
        self.playhead = 0.0
        self._photo = None
        self._preview_q = queue.Queue()
        self._wave_cache: dict[str, list[float]] = {}
        self._wave_pending: set[str] = set()
        self._wave_q = queue.Queue()
        self._build_ui()
        self.refresh()
        self.root.after(200, self._poll_preview)
        if not core.find_ffmpeg():
            self.status("⚠ 没找到 ffmpeg，导入/导出前请先安装（见 README）")

    # ---------- 界面 ----------
    def _btn(self, parent, text, cmd):
        return tk.Button(parent, text=text, command=cmd, bg=PANEL, fg=FG,
                         activebackground=ACCENT, relief="flat", padx=8, pady=4)

    def _build_ui(self):
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", padx=8, pady=6)
        for text, cmd in [
                ("＋导入视频", self.import_video), ("＋画中画", self.import_overlay),
                ("＋背景音乐", self.import_music),
                ("＋文字", self.add_text), ("导入字幕SRT", self.import_srt),
                ("撤销", self.undo), ("重做", self.redo),
                ("保存工程", self.save_project), ("打开工程", self.open_project),
                ("导出MP4", self.export)]:
            self._btn(top, text, cmd).pack(side="left", padx=2)
        tk.Label(top, text="画幅", bg=BG, fg=FG).pack(side="left", padx=(10, 2))
        self.aspect_var = tk.StringVar(value="16:9")
        box = ttk.Combobox(top, textvariable=self.aspect_var, width=6,
                           values=list(core.ASPECTS), state="readonly")
        box.pack(side="left")
        box.bind("<<ComboboxSelected>>", lambda _e: self.change_aspect())
        self.fit_var = tk.StringVar(value="pad")
        box2 = ttk.Combobox(top, textvariable=self.fit_var, width=8,
                            values=["pad", "fill"], state="readonly")
        box2.pack(side="left", padx=2)
        box2.bind("<<ComboboxSelected>>", lambda _e: self.change_aspect())
        tk.Label(top, text="导出预设", bg=BG, fg=FG).pack(side="left", padx=(10, 2))
        self.preset_var = tk.StringVar(value="原工程")
        ttk.Combobox(top, textvariable=self.preset_var, width=22,
                     values=["原工程"] + [ep["label"] for ep in
                                          core.EXPORT_PRESETS.values()],
                     state="readonly").pack(side="left")

        gen = tk.Frame(self.root, bg=BG)
        gen.pack(fill="x", padx=8, pady=(0, 6))
        tk.Label(gen, text="代码生成视频", bg=BG, fg=ACCENT).pack(side="left")
        self.gen_template_var = tk.StringVar(
            value=genvideo.list_templates()[0]["id"])
        ttk.Combobox(gen, textvariable=self.gen_template_var, width=18,
                     values=[t["id"] for t in genvideo.list_templates()],
                     state="readonly").pack(side="left", padx=4)
        tk.Label(gen, text="标题", bg=BG, fg=FG).pack(side="left")
        self.gen_title_var = tk.StringVar(value="小狗剪辑")
        tk.Entry(gen, textvariable=self.gen_title_var, width=16).pack(
            side="left", padx=4)
        self.gen_size_var = tk.StringVar(value="原尺寸")
        ttk.Combobox(gen, textvariable=self.gen_size_var, width=14,
                     values=["原尺寸", "竖屏1080x1920", "横屏1920x1080",
                             "小尺寸预览270x480"],
                     state="readonly").pack(side="left", padx=4)
        for text, cmd in [("套模板渲染", self.gen_from_template),
                          ("选脚本渲染", self.gen_from_script),
                          ("批量生成", self.gen_batch),
                          ("动效脚本", self.motion_script)]:
            self._btn(gen, text, cmd).pack(side="left", padx=2)

        mid = tk.Frame(self.root, bg=BG)
        mid.pack(fill="both", expand=True, padx=8)
        left = tk.Frame(mid, bg=PANEL, width=240)
        left.pack(side="left", fill="y", padx=(0, 8))
        tk.Label(left, text="主视频片段", bg=PANEL, fg=FG).pack(anchor="w", padx=6, pady=4)
        self.clip_list = tk.Listbox(left, bg="#22222a", fg=FG, height=6,
                                    selectbackground=ACCENT, exportselection=False)
        self.clip_list.pack(fill="x", padx=6)
        self.clip_list.bind("<<ListboxSelect>>", self._on_list_select)
        self._clip_panel(left)

        center = tk.Frame(mid, bg="#141418")
        center.pack(side="left", fill="both", expand=True)
        self.preview = tk.Label(center, bg="#141418", fg=FG,
                                text="导入视频后，拖动播放头预览画面")
        self.preview.pack(fill="both", expand=True)
        self.time_label = tk.Label(center, text="0.0s / 0.0s", bg="#141418", fg=FG)
        self.time_label.pack()
        self.seek = tk.Scale(center, from_=0, to=10, resolution=0.05,
                             orient="horizontal", bg=BG, fg=FG, highlightthickness=0,
                             command=lambda v: self.set_playhead(float(v)))
        self.seek.pack(fill="x", padx=8, pady=4)

        tk.Label(self.root, text="时间线（点击定位/选片段）", bg=BG, fg=FG).pack(anchor="w", padx=8)
        self.timeline = tk.Canvas(self.root, height=176, bg="#17171d",
                                  highlightthickness=0)
        self.timeline.pack(fill="x", padx=8, pady=(0, 4))
        self.timeline.bind("<Button-1>", self._on_timeline_click)
        self.status_label = tk.Label(self.root, text="就绪", bg=PANEL, fg=ACCENT,
                                     anchor="w", padx=8)
        self.status_label.pack(fill="x")

    def _clip_panel(self, parent):
        tk.Label(parent, text="选中片段", bg=PANEL, fg=FG).pack(anchor="w", padx=6, pady=(10, 2))
        self._btn(parent, "在播放头处分割", self.split_at_playhead).pack(fill="x", padx=6, pady=2)
        self._btn(parent, "删除片段", self.delete_selected).pack(fill="x", padx=6, pady=2)
        row = tk.Frame(parent, bg=PANEL); row.pack(fill="x", padx=6, pady=2)
        tk.Label(row, text="变速", bg=PANEL, fg=FG).pack(side="left")
        self.speed_var = tk.StringVar(value="1.0")
        tk.Entry(row, textvariable=self.speed_var, width=6).pack(side="left", padx=4)
        self._btn(row, "应用", self.apply_speed).pack(side="left")
        row = tk.Frame(parent, bg=PANEL); row.pack(fill="x", padx=6, pady=2)
        tk.Label(row, text="滤镜", bg=PANEL, fg=FG).pack(side="left")
        self.filter_var = tk.StringVar(value="原片")
        ttk.Combobox(row, textvariable=self.filter_var, width=8,
                     values=list(core.FILTER_PRESETS), state="readonly").pack(side="left", padx=4)
        self._btn(row, "应用", self.apply_filter).pack(side="left")
        row = tk.Frame(parent, bg=PANEL); row.pack(fill="x", padx=6, pady=2)
        tk.Label(row, text="转场", bg=PANEL, fg=FG).pack(side="left")
        self.trans_var = tk.StringVar(value="none")
        ttk.Combobox(row, textvariable=self.trans_var, width=10,
                     values=core.TRANSITIONS, state="readonly").pack(side="left", padx=4)
        self._btn(row, "应用", self.apply_transition).pack(side="left")
        self.mute_var = tk.BooleanVar(value=False)
        tk.Checkbutton(parent, text="片段静音", variable=self.mute_var, bg=PANEL,
                       fg=FG, selectcolor=BG, command=self.apply_mute).pack(anchor="w", padx=6)
        self.reverse_var = tk.BooleanVar(value=False)
        tk.Checkbutton(parent, text="倒放", variable=self.reverse_var, bg=PANEL,
                       fg=FG, selectcolor=BG, command=self.apply_reverse).pack(anchor="w", padx=6)
        tk.Label(parent, text="画中画（导入时生效）", bg=PANEL, fg=FG).pack(
            anchor="w", padx=6, pady=(10, 2))
        row = tk.Frame(parent, bg=PANEL); row.pack(fill="x", padx=6, pady=2)
        tk.Label(row, text="位置", bg=PANEL, fg=FG).pack(side="left")
        self.pip_pos_var = tk.StringVar(value="右下")
        ttk.Combobox(row, textvariable=self.pip_pos_var, width=8,
                     values=list(core.OVERLAY_POSITIONS),
                     state="readonly").pack(side="left", padx=4)
        row = tk.Frame(parent, bg=PANEL); row.pack(fill="x", padx=6, pady=2)
        tk.Label(row, text="关键帧", bg=PANEL, fg=FG).pack(side="left")
        self.pip_kf_var = tk.StringVar(value="无")
        ttk.Combobox(row, textvariable=self.pip_kf_var, width=10,
                     values=core.KEYFRAME_PRESETS,
                     state="readonly").pack(side="left", padx=4)
        row = tk.Frame(parent, bg=PANEL); row.pack(fill="x", padx=6, pady=2)
        tk.Label(row, text="文字动画", bg=PANEL, fg=FG).pack(side="left")
        self.text_anim_var = tk.StringVar(value="fade")
        ttk.Combobox(row, textvariable=self.text_anim_var, width=10,
                     values=core.TEXT_ANIMATIONS,
                     state="readonly").pack(side="left", padx=4)

    # ---------- 状态/刷新 ----------
    def status(self, text: str):
        self.status_label.config(text=text)

    @property
    def proj(self) -> dict:
        return self.editor.proj

    def refresh(self):
        proj = self.proj
        self.clip_list.delete(0, "end")
        for clip, start in clip_starts(proj):
            name = os.path.basename(clip["source"])
            self.clip_list.insert(
                "end", f"{start:5.1f}s {name} ({core.clip_duration(clip):.1f}s"
                       f" x{clip.get('speed', 1)})")
        total = core.total_duration(proj)
        self.seek.config(to=max(total, 0.1))
        self.time_label.config(text=f"{self.playhead:.1f}s / {total:.1f}s")
        self.aspect_var.set(proj.get("aspect", "16:9"))
        self.fit_var.set(proj.get("fit", "pad"))
        self._draw_timeline()
        self._update_preview()

    def _draw_timeline(self):
        c = self.timeline
        c.delete("all")
        width = max(c.winfo_width(), 900)
        total = max(core.total_duration(self.proj), 1.0)
        x0, x1 = 70, width - 16
        scale = (x1 - x0) / total
        rows = [("video", "视频"), ("overlay", "画中画"), ("audio", "音乐"),
                ("text", "文字"), ("subtitle", "字幕")]
        for r, (kind, label) in enumerate(rows):
            y = 6 + r * 33
            c.create_text(34, y + 13, text=label, fill=FG, font=("", 10))
            c.create_rectangle(x0, y, x1, y + 26, fill="#20202a", outline="")
            if kind == "video":
                items = [(clip, start, core.clip_duration(clip),
                          os.path.basename(clip["source"]))
                         for clip, start in clip_starts(self.proj)]
            elif kind == "subtitle":
                items = [({"id": f"sub{i}"}, s["start"], s["end"] - s["start"],
                          s["text"]) for i, s in enumerate(self.proj["subtitles"])]
            else:
                items = [(clip, clip.get("start", 0),
                          clip.get("duration", clip.get("out", 0) - clip.get("in", 0)),
                          clip.get("text", os.path.basename(clip.get("source", ""))))
                         for clip in core.track_of(self.proj, kind)["clips"]]
            for clip, start, dur, label_text in items:
                cx0 = x0 + start * scale
                cx1 = min(x1, max(cx0 + 8, x0 + (start + dur) * scale))
                outline = ACCENT if clip.get("id") == self.selected_id else ""
                c.create_rectangle(cx0, y + 2, cx1, y + 24,
                                   fill=TRACK_COLORS[kind], outline=outline, width=2)
                c.create_text(cx0 + 4, y + 14, text=str(label_text)[:18],
                              fill="white", anchor="w", font=("", 9))
                if kind == "audio":
                    self._draw_waveform(c, clip, cx0, cx1, y)
        px = x0 + self.playhead * scale
        c.create_line(px, 4, px, 172, fill=ACCENT, width=2)
        self._tl_geom = (x0, scale, total)

    def _update_preview(self):
        starts = clip_starts(self.proj)
        if not starts or not core.find_ffmpeg():
            return
        target = None
        for clip, start in starts:
            if start <= self.playhead <= start + core.clip_duration(clip):
                target = (clip, start)
        if target is None:
            target = starts[-1]
        clip, start = target
        local = (self.playhead - start) * float(clip.get("speed", 1.0))
        src_t = (clip["out"] - local) if clip.get("reverse") else (clip["in"] + local)
        src_t = max(clip["in"], min(clip["out"] - 0.03, src_t))

        def work():
            tmp = os.path.join(tempfile.gettempdir(), "puppy-cut-preview.png")
            proc = subprocess.run(
                [core.find_ffmpeg(), "-hide_banner", "-y", "-ss", f"{src_t:.3f}",
                 "-i", clip["source"], "-frames:v", "1",
                 "-vf", "scale=640:-2", tmp],
                capture_output=True)
            if proc.returncode == 0 and os.path.exists(tmp):
                self._preview_q.put(tmp)
        threading.Thread(target=work, daemon=True).start()

    def _poll_preview(self):
        try:
            while True:
                self._show_preview(self._preview_q.get_nowait())
        except queue.Empty:
            pass
        try:
            while True:
                self._wave_q.get_nowait()
                self._draw_timeline()
        except queue.Empty:
            pass
        self.root.after(200, self._poll_preview)

    def _show_preview(self, path: str):
        try:
            self._photo = tk.PhotoImage(file=path)
            self.preview.config(image=self._photo, text="")
        except tk.TclError:
            pass

    def _draw_waveform(self, c, clip, cx0, cx1, y):
        src = clip.get("source", "")
        peaks = self._wave_cache.get(src)
        if peaks is None:
            if src and src not in self._wave_pending and core.find_ffmpeg():
                self._wave_pending.add(src)
                def work():
                    try:
                        self._wave_cache[src] = core.waveform_peaks(src, 120)
                    except Exception:  # noqa: BLE001 - 波形失败不挡剪辑
                        self._wave_cache[src] = []
                    self._wave_q.put(src)  # 主线程轮询重绘，线程里不碰 tk
                threading.Thread(target=work, daemon=True).start()
            return
        if not peaks:
            return
        mid, amp = y + 14, 11
        step = max(1.0, (cx1 - cx0) / len(peaks))
        for i, peak in enumerate(peaks):
            x = cx0 + i * step
            if x > cx1:
                break
            h = max(1.0, peak * amp)
            c.create_line(x, mid - h, x, mid + h, fill="#bff0d0")

    # ---------- 操作 ----------
    def _guard(self, fn):
        try:
            fn()
        except Exception as e:  # noqa: BLE001 - GUI 统一提示
            messagebox.showerror("小狗剪辑", str(e))
            self.status(f"出错：{e}")

    def import_video(self):
        paths = filedialog.askopenfilenames(
            title="导入视频", filetypes=[("视频", "*.mp4 *.mov *.mkv *.avi *.webm *.m4v"),
                                        ("全部", "*.*")])
        if not paths:
            return
        def do():
            self.editor.checkpoint()
            for path in paths:
                core.add_video_clip(self.proj, path)
            self.status(f"已导入 {len(paths)} 个视频")
            self.refresh()
        self._guard(do)

    def import_overlay(self):
        path = filedialog.askopenfilename(
            title="导入画中画（视频/图片）",
            filetypes=[("视频/图片", "*.mp4 *.mov *.mkv *.webm *.png *.jpg *.jpeg *.webp"),
                       ("全部", "*.*")])
        if not path:
            return
        def do():
            self.editor.checkpoint()
            clip = core.add_overlay_clip(
                self.proj, path, start=self.playhead,
                position=self.pip_pos_var.get(), border=True)
            total = core.total_duration(self.proj)
            if total and self.playhead + core.overlay_duration(clip) > total:
                clip["out"] = clip["in"] + max(0.1, total - self.playhead)
            if self.pip_kf_var.get() != "无":
                core.apply_keyframe_preset(clip, self.pip_kf_var.get())
            self.status(f"已加画中画（{self.pip_pos_var.get()}"
                        f"，关键帧：{self.pip_kf_var.get()}）")
            self.refresh()
        self._guard(do)

    def import_music(self):
        path = filedialog.askopenfilename(
            title="导入背景音乐", filetypes=[("音频", "*.mp3 *.wav *.m4a *.flac *.ogg"),
                                             ("全部", "*.*")])
        if not path:
            return
        def do():
            self.editor.checkpoint()
            core.add_audio_clip(self.proj, path, volume=0.5, fade_in=0.5, fade_out=2.0)
            self.status("已加背景音乐")
            self.refresh()
        self._guard(do)

    def add_text(self):
        from tkinter import simpledialog
        text = simpledialog.askstring("文字贴纸", "输入文字：", parent=self.root)
        if not text:
            return
        self.editor.checkpoint()
        core.add_text_clip(self.proj, text, start=self.playhead, duration=3.0,
                           animation=self.text_anim_var.get())
        self.status(f"已加文字（播放头处 3 秒，动画 {self.text_anim_var.get()}）")
        self.refresh()

    def import_srt(self):
        path = filedialog.askopenfilename(title="导入 SRT 字幕",
                                          filetypes=[("字幕", "*.srt"), ("全部", "*.*")])
        if not path:
            return
        def do():
            self.editor.checkpoint()
            n = core.import_srt(self.proj, path)
            self.status(f"已导入 {n} 条字幕，导出时烧录")
            self.refresh()
        self._guard(do)

    def change_aspect(self):
        self.editor.checkpoint()
        core.set_aspect(self.proj, self.aspect_var.get(), self.fit_var.get())
        self.status(f"画幅 {self.aspect_var.get()}（{self.fit_var.get()}）")
        self.refresh()

    def undo(self):
        if self.editor.undo():
            self.refresh(); self.status("已撤销")

    def redo(self):
        if self.editor.redo():
            self.refresh(); self.status("已重做")

    def save_project(self):
        path = filedialog.asksaveasfilename(defaultextension=".json",
                                            filetypes=[("小狗剪辑工程", "*.json")])
        if path:
            core.save_project(self.proj, path)
            self.status(f"工程已保存：{path}")

    def open_project(self):
        path = filedialog.askopenfilename(filetypes=[("小狗剪辑工程", "*.json")])
        if not path:
            return
        def do():
            self.editor = core.Editor(core.load_project(path))
            self.selected_id, self.playhead = None, 0.0
            self.refresh(); self.status(f"已打开工程：{path}")
        self._guard(do)

    def set_playhead(self, value: float):
        self.playhead = value
        total = core.total_duration(self.proj)
        self.time_label.config(text=f"{value:.1f}s / {total:.1f}s")
        self._draw_timeline()
        self._update_preview()

    def _on_list_select(self, _event):
        sel = self.clip_list.curselection()
        if sel:
            self.selected_id = core.main_clips(self.proj)[sel[0]]["id"]
            self._sync_panel()
            self._draw_timeline()

    def _on_timeline_click(self, event):
        x0, scale, _total = getattr(self, "_tl_geom", (70, 10, 1))
        t = max(0.0, (event.x - x0) / scale)
        self.seek.set(min(t, core.total_duration(self.proj)))
        for clip, start in clip_starts(self.proj):
            if start <= t <= start + core.clip_duration(clip):
                self.selected_id = clip["id"]
                self._sync_panel()
                break
        self.set_playhead(min(t, core.total_duration(self.proj)))

    def _sync_panel(self):
        if not self.selected_id:
            return
        try:
            _track, clip = core.find_clip(self.proj, self.selected_id)
        except KeyError:
            return
        self.speed_var.set(str(clip.get("speed", 1.0)))
        self.filter_var.set(clip.get("filter", "原片"))
        self.trans_var.set((clip.get("transition") or {}).get("type", "none"))
        self.mute_var.set(bool(clip.get("mute")))
        self.reverse_var.set(bool(clip.get("reverse")))

    def _selected(self) -> dict:
        if not self.selected_id:
            raise ValueError("先在时间线/列表里选一个片段")
        return core.find_clip(self.proj, self.selected_id)[1]

    def split_at_playhead(self):
        def do():
            clip = self._selected()
            start = dict((c["id"], s) for c, s in clip_starts(self.proj))[clip["id"]]
            self.editor.checkpoint()
            core.split_clip(self.proj, clip["id"], self.playhead - start)
            self.status("已分割")
            self.refresh()
        self._guard(do)

    def delete_selected(self):
        def do():
            clip = self._selected()
            self.editor.checkpoint()
            core.delete_clip(self.proj, clip["id"])
            self.selected_id = None
            self.status("已删除片段")
            self.refresh()
        self._guard(do)

    def apply_speed(self):
        def do():
            clip = self._selected()
            speed = float(self.speed_var.get())
            if speed <= 0:
                raise ValueError("变速要大于 0")
            self.editor.checkpoint()
            clip["speed"] = speed
            self.refresh()
        self._guard(do)

    def apply_filter(self):
        def do():
            clip = self._selected()
            name = self.filter_var.get()
            self.editor.checkpoint()
            clip["filter"] = name
            (clip["brightness"], clip["contrast"],
             clip["saturation"]) = core.FILTER_PRESETS[name]
            self.refresh()
        self._guard(do)

    def apply_transition(self):
        def do():
            clip = self._selected()
            self.editor.checkpoint()
            t = self.trans_var.get()
            clip["transition"] = {"type": t,
                                  "duration": 0.5 if t != "none" else 0.0}
            self.status("转场已应用（与前一片段之间）")
            self.refresh()
        self._guard(do)

    def apply_mute(self):
        if self.selected_id:
            self.editor.checkpoint()
            self._selected()["mute"] = self.mute_var.get()
            self.refresh()

    def apply_reverse(self):
        if self.selected_id:
            self.editor.checkpoint()
            self._selected()["reverse"] = self.reverse_var.get()
            self.refresh()

    # ---------- 代码生成视频（模板/脚本/批量） ----------
    def _gen_size(self):
        return {"原尺寸": (None, None), "竖屏1080x1920": (1080, 1920),
                "横屏1920x1080": (1920, 1080),
                "小尺寸预览270x480": (270, 480)}[self.gen_size_var.get()]

    def _gen_render_async(self, label, work):
        self.status(f"代码生成渲染中…（{label}）")

        def run():
            try:
                msg = work()
                self.root.after(0, lambda: (self.status(msg),
                                            messagebox.showinfo("小狗剪辑", msg)))
            except Exception as e:  # noqa: BLE001
                self.root.after(0, lambda: (self.status(f"生成失败：{e}"),
                                            messagebox.showerror("小狗剪辑", str(e))))
        threading.Thread(target=run, daemon=True).start()

    def gen_from_template(self):
        path = filedialog.asksaveasfilename(
            title="套模板生成 MP4", defaultextension=".mp4",
            filetypes=[("MP4", "*.mp4")])
        if not path:
            return
        template_id = self.gen_template_var.get()
        title = self.gen_title_var.get().strip()
        width, height = self._gen_size()

        def work():
            params = {}
            tpl_params = genvideo.TEMPLATES[template_id]["params"]
            if title and "title" in tpl_params:
                params["title"] = title
            if title and "text" in tpl_params and "title" not in tpl_params:
                params["text"] = title
            info = genvideo.render_template(template_id, params, path,
                                            width=width, height=height)
            return (f"生成完成：{path}（{info['width']}x{info['height']}，"
                    f"{info['duration']:.1f}s）")
        self._gen_render_async(template_id, work)

    def gen_from_script(self):
        script_path = filedialog.askopenfilename(
            title="选场景脚本 JSON", filetypes=[("场景脚本", "*.json"),
                                                ("全部", "*.*")])
        if not script_path:
            return
        path = filedialog.asksaveasfilename(
            title="按脚本生成 MP4", defaultextension=".mp4",
            filetypes=[("MP4", "*.mp4")])
        if not path:
            return
        width, height = self._gen_size()

        def work():
            info = genvideo.render_script(genvideo.load_script(script_path),
                                          path, width=width, height=height)
            return (f"生成完成：{path}（{info['width']}x{info['height']}，"
                    f"{info['duration']:.1f}s，{info['scenes']} 个场景）")
        self._gen_render_async(os.path.basename(script_path), work)

    def gen_batch(self):
        params_path = filedialog.askopenfilename(
            title="选批量参数表（JSON 列表/CSV）",
            filetypes=[("参数表", "*.json *.csv"), ("全部", "*.*")])
        if not params_path:
            return
        out_dir = filedialog.askdirectory(title="选批量输出文件夹")
        if not out_dir:
            return
        template_id = self.gen_template_var.get()
        width, height = self._gen_size()

        def work():
            rows = genvideo.load_batch_params(params_path)
            results = genvideo.render_batch(
                template_id, rows, out_dir, width=width, height=height)
            ok = sum(1 for r in results if r["ok"])
            msg = f"批量生成完成：{ok}/{len(results)} 条，输出到 {out_dir}"
            failed = [r for r in results if not r["ok"]]
            if failed:
                msg += "\n失败：" + "；".join(
                    f"第{r['index'] + 1}条 {r['error']}" for r in failed[:3])
            return msg
        self._gen_render_async(f"批量 {template_id}", work)

    def motion_script(self):
        """导出错峰入场动效场景脚本（标题上浮+弹簧弹出，可再改参数）。"""
        from tkinter import filedialog
        from . import motion
        path = filedialog.asksaveasfilename(
            defaultextension=".json", initialfile="动效脚本.json",
            filetypes=[("JSON", "*.json")])
        if not path:
            return
        tl = motion.build_stagger_timeline(["fade-up", "pop-spring"],
                                           duration=0.8, delay=0.15)
        out = motion.to_scene_script(
            tl, title=self.gen_title_var.get() or "标题", subtitle="小狗剪辑动效")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        self.status(f"动效脚本已导出：{path}（script 可选脚本渲染，motion 为关键帧参数）")

    def export(self):
        if not core.main_clips(self.proj):
            messagebox.showinfo("小狗剪辑", "先导入视频素材")
            return
        path = filedialog.asksaveasfilename(
            title="导出 MP4", defaultextension=".mp4",
            filetypes=[("MP4", "*.mp4")])
        if not path:
            return
        preset_label = self.preset_var.get()
        self.status(f"渲染中…（ffmpeg，预设：{preset_label}）")
        proj = self.proj

        def work():
            try:
                info = core.render_project(
                    proj, path,
                    export_preset_name=None if preset_label == "原工程"
                    else preset_label)
                msg = (f"导出完成：{path}（{info['width']}x{info['height']}，"
                       f"{info['duration']:.1f}s）")
                self.root.after(0, lambda: (self.status(msg),
                                            messagebox.showinfo("小狗剪辑", msg)))
            except Exception as e:  # noqa: BLE001
                self.root.after(0, lambda: (self.status(f"导出失败：{e}"),
                                            messagebox.showerror("小狗剪辑", str(e))))
        threading.Thread(target=work, daemon=True).start()


def run_gui() -> None:
    root = tk.Tk()
    PuppyCutApp(root)
    root.mainloop()
