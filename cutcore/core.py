"""小狗剪辑核心：工程模型（多轨时间线）+ ffmpeg 渲染引擎。

设计：工程是一个纯 dict（可直接 JSON 保存），主视频轨片段顺序拼接，
转场用 ffmpeg xfade/acrossfade，文字用 drawtext(textfile 免转义)，
字幕用 subtitles 滤镜烧录，背景音乐 amix 混音。
渲染借系统 ffmpeg；没有 ffmpeg 时诚实报错并给出安装引导。
"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from array import array

ASPECTS = {  # 画幅 -> (宽, 高) 以 1080 为基准边
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "4:3": (1440, 1080),
    "3:4": (1080, 1440),
    "21:9": (2560, 1080),
}
TRANSITIONS = ["none", "fade", "fadeblack", "fadewhite", "dissolve",
               "wipeleft", "wiperight", "wipeup", "wipedown",
               "slideleft", "slideright", "slideup", "slidedown",
               "circleopen", "circleclose", "radial", "smoothleft",
               "smoothright", "smoothup", "smoothdown"]
FILTER_PRESETS = {  # 滤镜名 -> (亮度-1..1, 对比0..2, 饱和0..3, 色温提示)
    "原片": (0.0, 1.0, 1.0),
    "鲜艳": (0.02, 1.08, 1.45),
    "清新": (0.06, 0.98, 1.15),
    "暖阳": (0.04, 1.03, 1.25),
    "冷调": (-0.02, 1.05, 0.9),
    "黑白": (0.0, 1.1, 0.0),
    "复古": (0.03, 0.92, 0.75),
    "夜景": (0.1, 1.12, 1.1),
}


# 导出预设（学剪映/必剪的平台规格一键导出；码率参考 2026-12 调研，见 RESEARCH.md）
EXPORT_PRESETS = {
    "douyin": {"label": "抖音竖屏 1080x1920", "width": 1080, "height": 1920,
               "fps": 30, "bitrate": "12M", "maxrate": "16M", "audio_bitrate": "192k"},
    "bilibili": {"label": "B站横屏 1920x1080", "width": 1920, "height": 1080,
                 "fps": 30, "bitrate": "16M", "maxrate": "20M", "audio_bitrate": "320k"},
    "bilibili2k": {"label": "B站2K超采样 2560x1440", "width": 2560, "height": 1440,
                   "fps": 30, "bitrate": "25M", "maxrate": "30M", "audio_bitrate": "320k"},
    "xiaohongshu": {"label": "小红书竖屏 1080x1440", "width": 1080, "height": 1440,
                    "fps": 30, "bitrate": "10M", "maxrate": "14M", "audio_bitrate": "192k"},
    "shipinhao": {"label": "微信视频号 1080x1920", "width": 1080, "height": 1920,
                  "fps": 30, "bitrate": "10M", "maxrate": "14M", "audio_bitrate": "192k"},
    "youtube": {"label": "YouTube横屏 1920x1080", "width": 1920, "height": 1080,
                "fps": 30, "bitrate": "16M", "maxrate": "20M", "audio_bitrate": "320k"},
    "square": {"label": "方形 1080x1080", "width": 1080, "height": 1080,
               "fps": 30, "bitrate": "10M", "maxrate": "14M", "audio_bitrate": "192k"},
}
# 画中画位置预设：(x, y) 为 (画布-小窗) 的比例，0=贴左/上，1=贴右/下
OVERLAY_POSITIONS = {
    "左上": (0.03, 0.03), "右上": (0.97, 0.03), "左下": (0.03, 0.97),
    "右下": (0.97, 0.97), "居中": (0.5, 0.5), "底部居中": (0.5, 0.97),
}
TEXT_ANIMATIONS = ["none", "fade", "slide_up", "slide_down", "pop"]
KEYFRAME_EASINGS = ["linear", "ease_in", "ease_out", "ease_in_out", "smooth"]
KEYFRAME_PRESETS = ["无", "淡入淡出", "滑入", "放大入场", "横向漂移", "呼吸缩放"]
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")


def export_preset(name: str) -> dict:
    """按别名或中文标签找导出预设。"""
    if name in EXPORT_PRESETS:
        return EXPORT_PRESETS[name]
    for preset in EXPORT_PRESETS.values():
        if preset["label"] == name or preset["label"].startswith(name):
            return preset
    raise ValueError(f"没有导出预设 {name}，可选：{', '.join(EXPORT_PRESETS)}")


class FFmpegMissing(RuntimeError):
    pass


def find_ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def find_ffprobe() -> str | None:
    return shutil.which("ffprobe")


def require_ffmpeg() -> str:
    path = find_ffmpeg()
    if path:
        return path
    if sys.platform.startswith("win"):
        hint = "Windows：winget install Gyan.FFmpeg，或到 ffmpeg.org 下载后把 bin 加入 PATH"
    elif sys.platform == "darwin":
        hint = "macOS：brew install ffmpeg"
    else:
        hint = "Linux：sudo apt install ffmpeg（或对应发行版包管理器）"
    raise FFmpegMissing(
        "没有找到 ffmpeg，小狗剪辑靠它渲染视频。\n安装方法：" + hint +
        "\n装好后重新打开小狗剪辑即可，不需要付费、没有水印。")


def run_ffmpeg(args: list[str], cwd: str | None = None) -> subprocess.CompletedProcess:
    exe = require_ffmpeg()
    proc = subprocess.run([exe, "-hide_banner", "-y", *args],
                          capture_output=True, text=True, cwd=cwd)
    if proc.returncode != 0:
        tail = "\n".join((proc.stderr or "").strip().splitlines()[-12:])
        raise RuntimeError(f"ffmpeg 渲染失败：\n{tail}")
    return proc


def probe(path: str) -> dict:
    """用 ffprobe 读素材信息；没有 ffprobe 时退回 ffmpeg -i 解析时长。"""
    if not os.path.exists(path):
        raise FileNotFoundError(f"素材不存在：{path}")
    exe = find_ffprobe()
    info = {"path": os.path.abspath(path), "duration": 0.0, "width": 0,
            "height": 0, "fps": 0.0, "has_video": False, "has_audio": False,
            "video_codec": "", "audio_codec": ""}
    if exe:
        proc = subprocess.run(
            [exe, "-v", "quiet", "-print_format", "json",
             "-show_format", "-show_streams", path],
            capture_output=True, text=True)
        if proc.returncode == 0:
            data = json.loads(proc.stdout or "{}")
            info["duration"] = float(data.get("format", {}).get("duration") or 0)
            for st in data.get("streams", []):
                if st.get("codec_type") == "video" and not info["has_video"]:
                    info["has_video"] = True
                    info["width"] = int(st.get("width") or 0)
                    info["height"] = int(st.get("height") or 0)
                    info["video_codec"] = st.get("codec_name", "")
                    rate = st.get("avg_frame_rate") or "0/1"
                    try:
                        num, den = rate.split("/")
                        info["fps"] = round(float(num) / float(den), 3) if float(den) else 0
                    except (ValueError, ZeroDivisionError):
                        pass
                    if not info["duration"]:
                        info["duration"] = float(st.get("duration") or 0)
                elif st.get("codec_type") == "audio" and not info["has_audio"]:
                    info["has_audio"] = True
                    info["audio_codec"] = st.get("codec_name", "")
            return info
    # 无 ffprobe：解析 ffmpeg -i 输出
    exe = require_ffmpeg()
    proc = subprocess.run([exe, "-hide_banner", "-i", path],
                          capture_output=True, text=True)
    text = proc.stderr or ""
    m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", text)
    if m:
        info["duration"] = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    m = re.search(r"Video:\s*(\w+).*?(\d{2,5})x(\d{2,5})", text)
    if m:
        info.update(has_video=True, video_codec=m[1],
                    width=int(m[2]), height=int(m[3]))
    m = re.search(r"Audio:\s*(\w+)", text)
    if m:
        info.update(has_audio=True, audio_codec=m[1])
    return info


# ---------------- 工程模型 ----------------

def _uid() -> str:
    return uuid.uuid4().hex[:10]


def new_project(name: str = "未命名工程", aspect: str = "16:9",
                fps: int = 30) -> dict:
    if aspect not in ASPECTS:
        raise ValueError(f"不支持的画幅 {aspect}，可选：{', '.join(ASPECTS)}")
    w, h = ASPECTS[aspect]
    return {
        "app": "puppy-cut", "version": 1, "name": name,
        "width": w, "height": h, "fps": fps, "aspect": aspect,
        "fit": "pad",  # pad=完整画面加黑边 / fill=裁剪填满
        "tracks": [
            {"id": _uid(), "kind": "video", "name": "主视频", "clips": []},
            {"id": _uid(), "kind": "overlay", "name": "画中画", "clips": []},
            {"id": _uid(), "kind": "audio", "name": "背景音乐", "clips": []},
            {"id": _uid(), "kind": "text", "name": "文字", "clips": []},
        ],
        "subtitles": [],
    }


_TRACK_NAMES = {"video": "主视频", "overlay": "画中画", "audio": "背景音乐",
                "text": "文字"}


def track_of(proj: dict, kind: str) -> dict:
    for t in proj.setdefault("tracks", []):
        if t["kind"] == kind:
            return t
    if kind not in _TRACK_NAMES:
        raise ValueError(f"工程里没有 {kind} 轨道")
    track = {"id": _uid(), "kind": kind, "name": _TRACK_NAMES[kind], "clips": []}
    proj["tracks"].append(track)
    return track


def clip_duration(clip: dict) -> float:
    return max(0.0, (clip["out"] - clip["in"]) / float(clip.get("speed", 1.0)))


def main_clips(proj: dict) -> list[dict]:
    return track_of(proj, "video")["clips"]


def total_duration(proj: dict) -> float:
    total = 0.0
    for i, clip in enumerate(main_clips(proj)):
        total += clip_duration(clip)
        if i > 0:
            total -= float((clip.get("transition") or {}).get("duration", 0) or 0)
    return max(0.0, total)


def add_video_clip(proj: dict, source: str, in_: float = 0.0,
                   out: float | None = None, speed: float = 1.0,
                   reverse: bool = False, volume: float = 1.0,
                   mute: bool = False, filter_name: str = "原片",
                   transition: str = "none",
                   transition_duration: float = 0.5) -> dict:
    info = probe(source)
    if not info["has_video"]:
        raise ValueError(f"这不是视频素材：{source}")
    if out is None:
        out = info["duration"]
    if not (0 <= in_ < out <= info["duration"] + 0.05):
        raise ValueError(f"裁剪范围不合法：{in_}~{out}，素材时长 {info['duration']:.2f}s")
    if speed <= 0:
        raise ValueError("变速倍率必须大于 0")
    if transition not in TRANSITIONS:
        raise ValueError(f"不支持的转场 {transition}")
    bright, contrast, saturation = FILTER_PRESETS.get(filter_name, (0, 1, 1))
    clip = {
        "id": _uid(), "source": os.path.abspath(source),
        "in": float(in_), "out": float(out), "speed": float(speed),
        "reverse": bool(reverse), "volume": float(volume), "mute": bool(mute),
        "brightness": bright, "contrast": contrast, "saturation": saturation,
        "filter": filter_name, "has_audio": info["has_audio"],
        "transition": {"type": transition,
                       "duration": float(transition_duration) if transition != "none" else 0.0},
    }
    main_clips(proj).append(clip)
    return clip


def add_audio_clip(proj: dict, source: str, start: float = 0.0,
                   in_: float = 0.0, out: float | None = None,
                   volume: float = 0.6, fade_in: float = 0.0,
                   fade_out: float = 0.0) -> dict:
    info = probe(source)
    if not info["has_audio"]:
        raise ValueError(f"这不是音频素材：{source}")
    if out is None:
        out = info["duration"]
    clip = {"id": _uid(), "source": os.path.abspath(source),
            "start": float(start), "in": float(in_), "out": float(out),
            "volume": float(volume), "fade_in": float(fade_in),
            "fade_out": float(fade_out)}
    track_of(proj, "audio")["clips"].append(clip)
    return clip


def add_text_clip(proj: dict, text: str, start: float = 0.0,
                  duration: float = 3.0, size: int = 64,
                  color: str = "white", x: str = "(w-text_w)/2",
                  y: str = "h-text_h-60", box: bool = True,
                  animation: str = "none") -> dict:
    if not text.strip():
        raise ValueError("文字不能为空")
    if animation not in TEXT_ANIMATIONS:
        raise ValueError(f"不支持的文字动画 {animation}，可选：{TEXT_ANIMATIONS}")
    clip = {"id": _uid(), "text": text, "start": float(start),
            "duration": float(duration), "size": int(size), "color": color,
            "x": x, "y": y, "box": bool(box), "animation": animation}
    track_of(proj, "text")["clips"].append(clip)
    return clip


def overlay_duration(clip: dict) -> float:
    return max(0.0, float(clip["out"]) - float(clip["in"]))


def add_overlay_clip(proj: dict, source: str, start: float = 0.0,
                     in_: float = 0.0, out: float | None = None,
                     duration: float | None = None, scale: float = 0.32,
                     x: float = 0.97, y: float = 0.97,
                     position: str | None = None, opacity: float = 1.0,
                     volume: float = 0.0, border: bool = False,
                     keyframes: list[dict] | None = None) -> dict:
    """画中画：把视频/图片叠到主画面上（学剪映画中画轨）。

    scale=小窗宽占画布宽的比例；x/y=小窗在 (画布-小窗) 中的比例位置
    （0 贴左/上，1 贴右/下），或用 position 预设名。volume=0 默认静音。
    keyframes 见 add_keyframe。
    """
    info = probe(source)
    is_image = source.lower().endswith(IMAGE_EXTS)
    if not info["has_video"]:
        raise ValueError(f"画中画素材不是视频/图片：{source}")
    if position is not None:
        if position not in OVERLAY_POSITIONS:
            raise ValueError(f"没有位置预设 {position}，可选：{list(OVERLAY_POSITIONS)}")
        x, y = OVERLAY_POSITIONS[position]
    if not 0.05 <= scale <= 1.5:
        raise ValueError("画中画 scale 要在 0.05~1.5（占画布宽比例）")
    if not 0.0 <= opacity <= 1.0:
        raise ValueError("不透明度要在 0~1")
    if is_image:
        dur = float(duration or 3.0)
        out = in_ + dur
    else:
        if out is None:
            out = in_ + duration if duration else info["duration"]
        if not (0 <= in_ < out <= info["duration"] + 0.05):
            raise ValueError(f"画中画裁剪范围不合法：{in_}~{out}，素材时长 {info['duration']:.2f}s")
    if out - in_ <= 0:
        raise ValueError("画中画时长要大于 0")
    clip = {"id": _uid(), "source": os.path.abspath(source),
            "media": "image" if is_image else "video",
            "start": float(start), "in": float(in_), "out": float(out),
            "scale": float(scale), "x": float(x), "y": float(y),
            "opacity": float(opacity), "volume": float(volume),
            "border": bool(border), "has_audio": info["has_audio"],
            "src_width": info["width"], "src_height": info["height"],
            "keyframes": []}
    track_of(proj, "overlay")["clips"].append(clip)
    for kf in keyframes or []:
        add_keyframe(clip, **kf)
    return clip


def add_keyframe(clip: dict, t: float, x: float | None = None,
                 y: float | None = None, scale: float | None = None,
                 opacity: float | None = None,
                 easing: str = "linear") -> dict:
    """给画中画片段打关键帧（学剪映关键帧：位置/缩放/不透明度随时间变）。

    t 是相对片段起点的秒数；只填要动画的属性；easing 是到下一关键帧的缓动。
    """
    dur = overlay_duration(clip)
    if not 0 <= t <= dur + 0.001:
        raise ValueError(f"关键帧时间 {t} 超出片段时长 {dur:.2f}s")
    if easing not in KEYFRAME_EASINGS:
        raise ValueError(f"不支持的缓动 {easing}，可选：{KEYFRAME_EASINGS}")
    if opacity is not None and not 0.0 <= opacity <= 1.0:
        raise ValueError("关键帧不透明度要在 0~1")
    if scale is not None and not 0.05 <= scale <= 1.5:
        raise ValueError("关键帧 scale 要在 0.05~1.5")
    kf = {"t": float(t), "easing": easing}
    for key, val in (("x", x), ("y", y), ("scale", scale), ("opacity", opacity)):
        if val is not None:
            kf[key] = float(val)
    if len(kf) <= 2:
        raise ValueError("关键帧至少要带一个属性（x/y/scale/opacity）")
    clip.setdefault("keyframes", []).append(kf)
    clip["keyframes"].sort(key=lambda k: k["t"])
    return kf


def apply_keyframe_preset(clip: dict, name: str) -> dict:
    """一键关键帧动画预设（学 CapCut/BetterCut 的一键动画，生成普通关键帧可再改）。"""
    if name not in KEYFRAME_PRESETS:
        raise ValueError(f"没有关键帧预设 {name}，可选：{KEYFRAME_PRESETS}")
    clip["keyframes"] = []
    dur = overlay_duration(clip)
    x, y, scale, opacity = clip["x"], clip["y"], clip["scale"], clip["opacity"]
    edge = min(0.5, dur / 3)
    if name == "淡入淡出":
        add_keyframe(clip, 0, opacity=0.0, easing="ease_out")
        add_keyframe(clip, edge, opacity=opacity)
        add_keyframe(clip, max(edge, dur - edge), opacity=opacity, easing="ease_in")
        add_keyframe(clip, dur, opacity=0.0)
    elif name == "滑入":
        add_keyframe(clip, 0, x=1.6, opacity=0.0, easing="ease_out")
        add_keyframe(clip, min(0.6, dur), x=x, opacity=opacity)
    elif name == "放大入场":
        add_keyframe(clip, 0, scale=max(0.05, scale * 0.3), opacity=0.0,
                     easing="ease_out")
        add_keyframe(clip, min(0.6, dur), scale=scale, opacity=opacity)
    elif name == "横向漂移":
        add_keyframe(clip, 0, x=0.03, y=y, easing="ease_in_out")
        add_keyframe(clip, dur, x=0.97, y=y)
    elif name == "呼吸缩放":
        add_keyframe(clip, 0, scale=scale, easing="smooth")
        add_keyframe(clip, dur / 2, scale=min(1.5, scale * 1.25), easing="smooth")
        add_keyframe(clip, dur, scale=scale)
    return clip


def _eased(easing: str, p: str) -> str:
    if easing == "ease_in":
        return f"({p})*({p})"
    if easing == "ease_out":
        return f"(1-(1-({p}))*(1-({p})))"
    if easing == "ease_in_out":
        return f"if(lt({p},0.5),2*({p})*({p}),1-2*(1-({p}))*(1-({p})))"
    if easing == "smooth":
        return f"({p})*({p})*(3-2*({p}))"
    return f"({p})"


def keyframe_expr(clip: dict, prop: str, start_abs: float,
                  var: str = "t") -> str:
    """把某属性的关键帧编译成 ffmpeg 表达式（var 是时间变量名 t/T）。"""
    base = float(clip[prop])
    points = [(float(k["t"]), float(k[prop]), k.get("easing", "linear"))
              for k in clip.get("keyframes", []) if prop in k]
    if not points:
        return f"{base:.6f}"
    expr = f"{points[-1][1]:.6f}"
    for i in range(len(points) - 2, -1, -1):
        t0, v0, easing = points[i]
        t1, v1, _ = points[i + 1]
        a0, a1 = start_abs + t0, start_abs + t1
        if a1 - a0 < 1e-6:
            seg = f"{v1:.6f}"
        else:
            p = f"clip(({var}-{a0:.3f})/{a1 - a0:.3f},0,1)"
            seg = f"({v0:.6f}+({v1 - v0:.6f})*{_eased(easing, p)})"
        expr = f"if(lt({var},{a1:.3f}),{seg},{expr})"
    first_t = start_abs + points[0][0]
    return f"if(lt({var},{first_t:.3f}),{points[0][1]:.6f},{expr})"


def find_clip(proj: dict, clip_id: str) -> tuple[dict, dict]:
    for t in proj["tracks"]:
        for c in t["clips"]:
            if c["id"] == clip_id:
                return t, c
    raise KeyError(f"找不到片段 {clip_id}")


def delete_clip(proj: dict, clip_id: str) -> dict:
    track, clip = find_clip(proj, clip_id)
    track["clips"].remove(clip)
    return clip


def split_clip(proj: dict, clip_id: str, at_seconds: float) -> tuple[dict, dict]:
    """在片段内部 at_seconds 处（相对片段起点，时间线秒）分割主视频片段。"""
    track, clip = find_clip(proj, clip_id)
    if track["kind"] != "video":
        raise ValueError("只有主视频片段能分割")
    dur = clip_duration(clip)
    if not (0.05 < at_seconds < dur - 0.05):
        raise ValueError(f"分割点要在片段内部（0~{dur:.2f}s），给了 {at_seconds}")
    src_at = clip["in"] + at_seconds * float(clip.get("speed", 1.0))
    left = copy.deepcopy(clip)
    right = copy.deepcopy(clip)
    left["out"] = src_at
    right["in"] = src_at
    right["id"] = _uid()
    right["transition"] = {"type": "none", "duration": 0.0}
    idx = track["clips"].index(clip)
    track["clips"][idx:idx + 1] = [left, right]
    return left, right


def set_aspect(proj: dict, aspect: str, fit: str | None = None) -> None:
    if aspect not in ASPECTS:
        raise ValueError(f"不支持的画幅 {aspect}")
    proj["aspect"] = aspect
    proj["width"], proj["height"] = ASPECTS[aspect]
    if fit:
        if fit not in ("pad", "fill"):
            raise ValueError("fit 只能是 pad（加黑边）或 fill（裁剪填满）")
        proj["fit"] = fit


class Editor:
    """带撤销/重做的工程编辑器（快照栈）。"""

    def __init__(self, proj: dict):
        self.proj = proj
        self._undo: list[dict] = []
        self._redo: list[dict] = []

    def checkpoint(self) -> None:
        self._undo.append(copy.deepcopy(self.proj))
        self._redo.clear()

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(copy.deepcopy(self.proj))
        self.proj = self._undo.pop()
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(copy.deepcopy(self.proj))
        self.proj = self._redo.pop()
        return True


def save_project(proj: dict, path: str) -> str:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(proj, f, ensure_ascii=False, indent=2)
    return path


def load_project(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        proj = json.load(f)
    if proj.get("app") != "puppy-cut":
        raise ValueError("这不是小狗剪辑的工程文件")
    proj.setdefault("subtitles", [])
    for kind in _TRACK_NAMES:  # v1.0 工程没有画中画轨，打开时补齐
        track_of(proj, kind)
    return proj


# ---------------- 字幕 SRT ----------------

def _srt_time(sec: float) -> str:
    sec = max(0.0, sec)
    ms = int(round((sec - int(sec)) * 1000))
    s = int(sec)
    if ms == 1000:
        s, ms = s + 1, 0
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d},{ms:03d}"


def format_srt(subtitles: list[dict]) -> str:
    blocks = []
    for i, sub in enumerate(sorted(subtitles, key=lambda x: x["start"]), 1):
        blocks.append(f"{i}\n{_srt_time(sub['start'])} --> {_srt_time(sub['end'])}\n{sub['text']}\n")
    return "\n".join(blocks)


def parse_srt(text: str) -> list[dict]:
    subs = []
    pattern = re.compile(
        r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)\s*\n(.*?)(?=\n\s*\n|\Z)",
        re.S)
    for m in pattern.finditer(text.replace("\r\n", "\n")):
        start = int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) + int(m[4]) / 1000
        end = int(m[5]) * 3600 + int(m[6]) * 60 + int(m[7]) + int(m[8]) / 1000
        body = re.sub(r"<[^>]+>", "", m[9]).strip()
        if body:
            subs.append({"start": start, "end": end, "text": body})
    return subs


def add_subtitle(proj: dict, start: float, end: float, text: str) -> dict:
    if end <= start:
        raise ValueError("字幕结束时间要大于开始时间")
    sub = {"start": float(start), "end": float(end), "text": text}
    proj["subtitles"].append(sub)
    proj["subtitles"].sort(key=lambda x: x["start"])
    return sub


def import_srt(proj: dict, path: str) -> int:
    with open(path, encoding="utf-8-sig") as f:
        subs = parse_srt(f.read())
    proj["subtitles"].extend(subs)
    proj["subtitles"].sort(key=lambda x: x["start"])
    return len(subs)


def export_srt(proj: dict, path: str) -> str:
    with open(path, "w", encoding="utf-8") as f:
        f.write(format_srt(proj["subtitles"]))
    return path


# ---------------- 渲染引擎 ----------------

def atempo_chain(speed: float) -> str:
    """atempo 单个只支持 0.5~2.0，链式拆分。"""
    if abs(speed - 1.0) < 1e-6:
        return ""
    parts = []
    s = float(speed)
    while s > 2.0:
        parts.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        parts.append("atempo=0.5")
        s /= 0.5
    parts.append(f"atempo={s:.6f}")
    return ",".join(parts) + ","


def find_font() -> str | None:
    candidates = [
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\arial.ttf",
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    # 兜底：在常见字体目录里找一个 ttf/ttc
    for base in ("/usr/share/fonts",):
        for root, _dirs, files in os.walk(base):
            for fn in files:
                if fn.lower().endswith((".ttf", ".ttc")) and "CJK" in fn:
                    return os.path.join(root, fn)
    for root, _dirs, files in os.walk("/usr/share/fonts"):
        for fn in files:
            if fn.lower().endswith(".ttf"):
                return os.path.join(root, fn)
    return None


def _escape_filter_path(path: str) -> str:
    return path.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def build_render(proj: dict, width: int | None = None,
                 height: int | None = None,
                 fps: int | None = None) -> tuple[list, str, dict]:
    """构建 (输入文件列表, filter_complex, 附带文件{相对名: 内容})。

    附带文件是文字 textfile 与字幕 srt，渲染时写进临时目录并以相对名引用，
    避免中文/冒号转义问题。
    """
    clips = main_clips(proj)
    if not clips:
        raise ValueError("主视频轨是空的，先导入素材")
    W = int(width or proj["width"])
    H = int(height or proj["height"])
    fps = int(fps or proj.get("fps", 30))
    fit = proj.get("fit", "pad")
    inputs: list[tuple[list[str], str]] = []  # (输入选项, 路径)
    index_of: dict[tuple, int] = {}

    def input_idx(path: str, opts: tuple = ()) -> int:
        key = (path, opts)
        if key not in index_of:
            index_of[key] = len(inputs)
            inputs.append((list(opts), path))
        return index_of[key]

    chains: list[str] = []
    side_files: dict[str, str] = {}
    for i, clip in enumerate(clips):
        idx = input_idx(clip["source"])
        speed = float(clip.get("speed", 1.0))
        dur = clip_duration(clip)
        if fit == "fill":
            scale = (f"scale={W}:{H}:force_original_aspect_ratio=increase,"
                     f"crop={W}:{H}")
        else:
            scale = (f"scale={W}:{H}:force_original_aspect_ratio=decrease,"
                     f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black")
        eq = (f"eq=brightness={clip.get('brightness', 0)}:"
              f"contrast={clip.get('contrast', 1)}:"
              f"saturation={clip.get('saturation', 1)}")
        vchain = f"[{idx}:v]trim=start={clip['in']:.3f}:end={clip['out']:.3f},setpts=PTS-STARTPTS"
        if clip.get("reverse"):
            vchain += ",reverse"
        vchain += (f",setpts=(PTS-STARTPTS)/{speed:.6f},fps={fps},{scale},"
                   f"{eq},setsar=1,format=yuv420p[v{i}]")
        chains.append(vchain)
        if clip.get("has_audio") and not clip.get("mute"):
            achain = (f"[{idx}:a]atrim=start={clip['in']:.3f}:end={clip['out']:.3f},"
                      f"asetpts=PTS-STARTPTS")
            if clip.get("reverse"):
                achain += ",areverse"
            achain += (f",{atempo_chain(speed)}volume={clip.get('volume', 1.0)},"
                       f"aresample=48000,"
                       f"aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]")
        else:
            achain = (f"anullsrc=channel_layout=stereo:sample_rate=48000,"
                      f"atrim=0:{dur:.3f},asetpts=PTS-STARTPTS,"
                      f"aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]")
        chains.append(achain)

    # 顺序合并：转场 xfade/acrossfade，否则 concat
    cur_v, cur_a = "v0", "a0"
    cur_dur = clip_duration(clips[0])
    for i in range(1, len(clips)):
        trans = clips[i].get("transition") or {}
        ttype = trans.get("type", "none")
        tdur = float(trans.get("duration", 0) or 0)
        tdur = min(tdur, cur_dur - 0.05, clip_duration(clips[i]) - 0.05)
        if ttype != "none" and tdur > 0.02:
            offset = cur_dur - tdur
            chains.append(
                f"[{cur_v}][v{i}]xfade=transition={ttype}:duration={tdur:.3f}"
                f":offset={offset:.3f}[mv{i}]")
            chains.append(f"[{cur_a}][a{i}]acrossfade=d={tdur:.3f}[ma{i}]")
            cur_dur += clip_duration(clips[i]) - tdur
        else:
            chains.append(f"[{cur_v}][v{i}]concat=n=2:v=1:a=0[mv{i}]")
            chains.append(f"[{cur_a}][a{i}]concat=n=2:v=0:a=1[ma{i}]")
            cur_dur += clip_duration(clips[i])
        cur_v, cur_a = f"mv{i}", f"ma{i}"

    # 画中画叠加（关键帧驱动位置/缩放/不透明度）
    overlay_audio: list[str] = []
    for j, oclip in enumerate(track_of(proj, "overlay")["clips"]):
        start = float(oclip.get("start", 0))
        dur = overlay_duration(oclip)
        end = start + dur
        if oclip.get("media") == "image":
            opts = ("-loop", "1", "-framerate", str(fps),
                    "-t", f"{oclip['out']:.3f}")
            idx = input_idx(oclip["source"], opts)
        else:
            idx = input_idx(oclip["source"])
        src_w = int(oclip.get("src_width") or 16)
        src_h = int(oclip.get("src_height") or 9)
        has_scale_kf = any("scale" in k for k in oclip.get("keyframes", []))
        if has_scale_kf:
            sexpr = keyframe_expr(oclip, "scale", start)
            scale_f = (f"scale=w='max(2,trunc({W}*({sexpr})/2)*2)'"
                       f":h='max(2,trunc({W}*({sexpr})*{src_h}/{src_w}/2)*2)'"
                       f":eval=frame")
        else:
            bw = max(2, int(W * float(oclip["scale"])) // 2 * 2)
            bh = max(2, int(bw * src_h / src_w) // 2 * 2)
            scale_f = f"scale={bw}:{bh}"
        chain = (f"[{idx}:v]trim=start={oclip['in']:.3f}:end={oclip['out']:.3f},"
                 f"setpts=PTS-STARTPTS+{start:.3f}/TB,fps={fps},{scale_f},"
                 f"setsar=1,format=yuva420p")
        if oclip.get("border") and not has_scale_kf:
            chain += ",pad=iw+8:ih+8:4:4:color=white"
        if any("opacity" in k for k in oclip.get("keyframes", [])):
            oexpr = keyframe_expr(oclip, "opacity", start, var="T")
            chain += (f",geq=lum='p(X,Y)':cb='p(X,Y)':cr='p(X,Y)'"
                      f":a='alpha(X,Y)*clip({oexpr},0,1)'")
        elif float(oclip.get("opacity", 1.0)) < 1.0:
            chain += f",colorchannelmixer=aa={float(oclip['opacity']):.3f}"
        chain += f"[pip{j}]"
        chains.append(chain)
        xexpr = keyframe_expr(oclip, "x", start)
        yexpr = keyframe_expr(oclip, "y", start)
        chains.append(
            f"[{cur_v}][pip{j}]overlay=x='(W-w)*({xexpr})':y='(H-h)*({yexpr})'"
            f":enable='between(t,{start:.3f},{end:.3f})'"
            f":eof_action=pass:format=auto[ov{j}]")
        cur_v = f"ov{j}"
        if float(oclip.get("volume", 0)) > 0 and oclip.get("has_audio") \
                and oclip.get("media") != "image":
            delay_ms = int(start * 1000)
            chains.append(
                f"[{idx}:a]atrim=start={oclip['in']:.3f}:end={oclip['out']:.3f},"
                f"asetpts=PTS-STARTPTS,volume={float(oclip['volume']):.3f},"
                f"aresample=48000,"
                f"aformat=sample_fmts=fltp:channel_layouts=stereo,"
                f"adelay={delay_ms}|{delay_ms}[ova{j}]")
            overlay_audio.append(f"ova{j}")

    # 文字贴纸（可带入场动画：淡入/上滑/下滑/弹出）
    font = find_font()
    for j, tclip in enumerate(track_of(proj, "text")["clips"]):
        fname = f"text{j}.txt"
        side_files[fname] = tclip["text"]
        start = float(tclip["start"])
        end = start + float(tclip["duration"])
        anim = tclip.get("animation", "none")
        fade_d = min(0.4, float(tclip["duration"]) / 3)
        alpha = (f"if(lt(t,{start + fade_d:.3f}),(t-{start:.3f})/{fade_d:.3f},"
                 f"if(gt(t,{end - fade_d:.3f}),({end:.3f}-t)/{fade_d:.3f},1))")
        size_expr = str(tclip["size"])
        y_expr = str(tclip["y"])
        if anim == "pop":
            size_expr = (f"'{tclip['size']}*(0.5+0.5*min(1,"
                         f"max(0,(t-{start:.3f})/0.35)))'")
        elif anim in ("slide_up", "slide_down"):
            sign = "+" if anim == "slide_up" else "-"
            y_expr = (f"'({tclip['y']}){sign}60*(1-min(1,"
                      f"max(0,(t-{start:.3f})/0.4)))'")
        draw = f"drawtext=textfile={fname}:fontsize={size_expr}"
        draw += f":fontcolor={tclip['color']}:x={tclip['x']}:y={y_expr}"
        if anim != "none":
            draw += f":alpha='{alpha}'"
        if font:
            draw += f":fontfile='{_escape_filter_path(font)}'"
        if tclip.get("box"):
            draw += ":box=1:boxcolor=black@0.45:boxborderw=10"
        draw += f":enable='between(t,{start:.3f},{end:.3f})'"
        chains.append(f"[{cur_v}]{draw}[tv{j}]")
        cur_v = f"tv{j}"

    # 字幕烧录
    if proj.get("subtitles"):
        side_files["subs.srt"] = format_srt(proj["subtitles"])
        style = ("FontSize=20,PrimaryColour=&HFFFFFF,OutlineColour=&H90000000,"
                 "BorderStyle=1,Outline=2,Shadow=0,Alignment=2,MarginV=28")
        chains.append(f"[{cur_v}]subtitles=subs.srt:force_style='{style}'[sv]")
        cur_v = "sv"

    # 背景音乐混音
    audio_clips = track_of(proj, "audio")["clips"]
    if audio_clips or overlay_audio:
        labels = [cur_a, *overlay_audio]
        for k, aclip in enumerate(audio_clips):
            idx = input_idx(aclip["source"])
            dur = aclip["out"] - aclip["in"]
            chain = (f"[{idx}:a]atrim=start={aclip['in']:.3f}:end={aclip['out']:.3f},"
                     f"asetpts=PTS-STARTPTS,volume={aclip.get('volume', 0.6)}")
            if aclip.get("fade_in"):
                chain += f",afade=t=in:st=0:d={aclip['fade_in']:.3f}"
            if aclip.get("fade_out"):
                st = max(0.0, dur - float(aclip["fade_out"]))
                chain += f",afade=t=out:st={st:.3f}:d={aclip['fade_out']:.3f}"
            delay_ms = int(float(aclip.get("start", 0)) * 1000)
            chain += (f",aresample=48000,"
                      f"aformat=sample_fmts=fltp:channel_layouts=stereo,"
                      f"adelay={delay_ms}|{delay_ms}[bg{k}]")
            chains.append(chain)
            labels.append(f"bg{k}")
        joined = "".join(f"[{x}]" for x in labels)
        chains.append(f"{joined}amix=inputs={len(labels)}:duration=first"
                      f":dropout_transition=0:normalize=0[fa]")
        cur_a = "fa"

    chains.append(f"[{cur_v}]null[fv]")
    if cur_a != "fa":
        chains.append(f"[{cur_a}]anull[fa]")
    return inputs, ";".join(chains), side_files


def render_project(proj: dict, out_path: str, crf: int = 20,
                   bitrate: str | None = None, preset: str = "medium",
                   width: int | None = None, height: int | None = None,
                   audio_bitrate: str | None = None,
                   export_preset_name: str | None = None) -> dict:
    """渲染工程。export_preset_name 见 EXPORT_PRESETS（抖音/B站/小红书…），
    显式传的 width/height/bitrate 优先于预设。"""
    fps = None
    maxrate = None
    if export_preset_name:
        ep = export_preset(export_preset_name)
        width = width or ep["width"]
        height = height or ep["height"]
        fps = ep["fps"]
        bitrate = bitrate or ep["bitrate"]
        maxrate = ep.get("maxrate")
        audio_bitrate = audio_bitrate or ep["audio_bitrate"]
    audio_bitrate = audio_bitrate or "192k"
    inputs, graph, side_files = build_render(proj, width, height, fps=fps)
    out_path = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="puppy-cut-") as tmp:
        for name, content in side_files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(content)
        args: list[str] = []
        for opts, path in inputs:
            args += [*opts, "-i", path]
        args += ["-filter_complex", graph, "-map", "[fv]", "-map", "[fa]",
                 "-c:v", "libx264", "-preset", preset, "-pix_fmt", "yuv420p"]
        if bitrate:
            args += ["-b:v", bitrate]
            if maxrate:
                args += ["-maxrate", maxrate,
                         "-bufsize", str(int(float(maxrate.rstrip("Mk")) * 2)) + "M"]
        else:
            args += ["-crf", str(crf)]
        args += ["-c:a", "aac", "-b:a", audio_bitrate, "-ar", "48000",
                 "-color_primaries", "bt709", "-color_trc", "bt709",
                 "-colorspace", "bt709",
                 "-movflags", "+faststart", out_path]
        run_ffmpeg(args, cwd=tmp)
    return probe(out_path)


# ---------------- 单步工具（CLI/GUI 快捷操作） ----------------

def _one_clip_project(source: str, **kw) -> dict:
    proj = new_project()
    info = probe(source)
    if info["width"] and info["height"]:
        proj["width"] = info["width"] - info["width"] % 2
        proj["height"] = info["height"] - info["height"] % 2
    add_video_clip(proj, source, **kw)
    return proj


def trim_video(source: str, out_path: str, start: float = 0.0,
               end: float | None = None, lossless: bool = False) -> dict:
    """裁剪。lossless=True 时流拷贝不重编码（学 LosslessCut，快但切点落在关键帧附近）。"""
    info = probe(source)
    if end is None:
        end = info["duration"]
    if lossless:
        run_ffmpeg(["-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", source,
                    "-c", "copy", "-avoid_negative_ts", "make_zero",
                    os.path.abspath(out_path)])
        return probe(out_path)
    proj = _one_clip_project(source, in_=start, out=end)
    return render_project(proj, out_path)


def concat_videos(sources: list[str], out_path: str, transition: str = "none",
                  transition_duration: float = 0.5, aspect: str = "16:9") -> dict:
    proj = new_project(aspect=aspect)
    for i, src in enumerate(sources):
        add_video_clip(proj, src,
                       transition=transition if i else "none",
                       transition_duration=transition_duration)
    return render_project(proj, out_path)


def change_speed(source: str, out_path: str, speed: float) -> dict:
    return render_project(_one_clip_project(source, speed=speed), out_path)


def reverse_video(source: str, out_path: str) -> dict:
    return render_project(_one_clip_project(source, reverse=True), out_path)


def set_aspect_file(source: str, out_path: str, aspect: str,
                    fit: str = "pad") -> dict:
    proj = new_project(aspect=aspect)
    set_aspect(proj, aspect, fit)
    add_video_clip(proj, source)
    return render_project(proj, out_path)


def apply_filter(source: str, out_path: str, filter_name: str) -> dict:
    if filter_name not in FILTER_PRESETS:
        raise ValueError(f"没有滤镜 {filter_name}，可选：{', '.join(FILTER_PRESETS)}")
    return render_project(_one_clip_project(source, filter_name=filter_name),
                          out_path)


def add_text_file(source: str, out_path: str, text: str, start: float = 0.0,
                  duration: float = 3.0, size: int = 64,
                  animation: str = "none") -> dict:
    proj = _one_clip_project(source)
    add_text_clip(proj, text, start=start, duration=duration, size=size,
                  animation=animation)
    return render_project(proj, out_path)


def add_pip_file(source: str, overlay: str, out_path: str, start: float = 0.0,
                 scale: float = 0.32, position: str = "右下",
                 opacity: float = 1.0, volume: float = 0.0,
                 keyframe_preset: str = "无", border: bool = False) -> dict:
    """单步画中画：把 overlay 视频/图片叠到 source 上。"""
    proj = _one_clip_project(source)
    main_dur = total_duration(proj)
    clip = add_overlay_clip(proj, overlay, start=start, scale=scale,
                            position=position, opacity=opacity, volume=volume,
                            border=border)
    if start + overlay_duration(clip) > main_dur:  # 小窗不超出主片
        clip["out"] = clip["in"] + max(0.1, main_dur - start)
        clip["keyframes"] = [k for k in clip["keyframes"]
                             if k["t"] <= overlay_duration(clip)]
    if keyframe_preset != "无":
        apply_keyframe_preset(clip, keyframe_preset)
    return render_project(proj, out_path)


def burn_subtitles(source: str, srt_path: str, out_path: str) -> dict:
    proj = _one_clip_project(source)
    if import_srt(proj, srt_path) == 0:
        raise ValueError("SRT 里没有解析到字幕")
    return render_project(proj, out_path)


def add_bgm_file(source: str, music: str, out_path: str,
                 volume: float = 0.5, fade_out: float = 2.0,
                 mute_original: bool = False) -> dict:
    proj = _one_clip_project(source, mute=mute_original)
    dur = total_duration(proj)
    minfo = probe(music)
    add_audio_clip(proj, music, start=0.0, out=min(minfo["duration"], dur),
                   volume=volume, fade_in=0.5,
                   fade_out=min(fade_out, dur))
    return render_project(proj, out_path)


def extract_audio(source: str, out_path: str) -> dict:
    info = probe(source)
    if not info["has_audio"]:
        raise ValueError("这个视频没有音轨")
    run_ffmpeg(["-i", source, "-vn", "-c:a",
                "libmp3lame" if out_path.lower().endswith(".mp3") else "aac",
                "-b:a", "192k", os.path.abspath(out_path)])
    return probe(out_path)


def extract_cover(source: str, out_path: str, at: float = 1.0) -> str:
    run_ffmpeg(["-ss", f"{at:.3f}", "-i", source, "-frames:v", "1",
                "-q:v", "2", os.path.abspath(out_path)])
    return out_path


def make_gif(source: str, out_path: str, start: float = 0.0,
             duration: float = 3.0, width: int = 480, fps: int = 12) -> str:
    vf = (f"fps={fps},scale={width}:-1:flags=lanczos,split[s0][s1];"
          f"[s0]palettegen[p];[s1][p]paletteuse")
    run_ffmpeg(["-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", source,
                "-filter_complex", vf, os.path.abspath(out_path)])
    return out_path


def detect_silence(source: str, noise_db: float = -35.0,
                   min_silence: float = 0.5) -> list[tuple[float, float]]:
    """学 Auto-Editor：检测静音段，返回 [(开始, 结束), ...]。"""
    exe = require_ffmpeg()
    proc = subprocess.run(
        [exe, "-hide_banner", "-i", source, "-af",
         f"silencedetect=noise={noise_db}dB:d={min_silence}", "-f", "null", "-"],
        capture_output=True, text=True)
    segments = []
    start = None
    for line in (proc.stderr or "").splitlines():
        m = re.search(r"silence_start:\s*([\d.]+)", line)
        if m:
            start = float(m[1])
        m = re.search(r"silence_end:\s*([\d.]+)", line)
        if m and start is not None:
            segments.append((start, float(m[1])))
            start = None
    if start is not None:
        segments.append((start, probe(source)["duration"]))
    return segments


def auto_cut_silence(source: str, out_path: str, noise_db: float = -35.0,
                     min_silence: float = 0.5, padding: float = 0.1) -> dict:
    """自动剪掉静音段（口播粗剪），保留 padding 秒呼吸感。"""
    info = probe(source)
    silences = detect_silence(source, noise_db, min_silence)
    keep: list[tuple[float, float]] = []
    cursor = 0.0
    for s, e in silences:
        keep_end = min(info["duration"], s + padding)
        if keep_end - cursor > 0.1:
            keep.append((cursor, keep_end))
        cursor = max(cursor, e - padding)
    if info["duration"] - cursor > 0.1:
        keep.append((cursor, info["duration"]))
    if not keep:
        raise ValueError("整段都是静音，没什么可保留的")
    proj = new_project()
    if info["width"]:
        proj["width"] = info["width"] - info["width"] % 2
        proj["height"] = info["height"] - info["height"] % 2
    for s, e in keep:
        add_video_clip(proj, source, in_=s, out=e)
    result = render_project(proj, out_path)
    result["kept_segments"] = keep
    result["removed_silences"] = silences
    return result


# ---------------- 音频波形（学 Premiere/Kdenlive 时间线波形） ----------------

def waveform_peaks(source: str, buckets: int = 120) -> list[float]:
    """解码音频算每桶峰值（0~1），给 GUI 时间线画波形/CLI 查看。"""
    if not 10 <= buckets <= 2000:
        raise ValueError("buckets 要在 10~2000")
    info = probe(source)
    if not info["has_audio"]:
        raise ValueError("这个素材没有音轨，画不了波形")
    exe = require_ffmpeg()
    proc = subprocess.run(
        [exe, "-v", "error", "-i", source, "-map", "0:a:0",
         "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
        capture_output=True)
    if proc.returncode != 0:
        tail = (proc.stderr or b"").decode("utf-8", "replace").strip()[-300:]
        raise RuntimeError(f"波形解码失败：{tail}")
    samples = array("h")
    samples.frombytes(proc.stdout[: len(proc.stdout) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    if not samples:
        return [0.0] * buckets
    peaks = []
    n = len(samples)
    for i in range(buckets):
        lo, hi = n * i // buckets, max(n * i // buckets + 1, n * (i + 1) // buckets)
        peaks.append(round(max(abs(v) for v in samples[lo:hi]) / 32768.0, 4))
    return peaks


def waveform_png(source: str, out_path: str, width: int = 1200,
                 height: int = 240, color: str = "0xffb020") -> str:
    """把波形画成 PNG（ffmpeg showwavespic）。"""
    info = probe(source)
    if not info["has_audio"]:
        raise ValueError("这个素材没有音轨，画不了波形")
    run_ffmpeg(["-i", source, "-filter_complex",
                f"[0:a]showwavespic=s={width}x{height}:colors={color}[wf]",
                "-map", "[wf]", "-frames:v", "1", os.path.abspath(out_path)])
    return out_path


# ---------------- 封面模板（学剪映导出封面+标题） ----------------

def make_cover(source: str, out_path: str, at: float = 1.0, title: str = "",
               subtitle: str = "", width: int = 1080,
               height: int = 1920) -> str:
    """抽一帧裁成封面尺寸，可叠大标题/副标题（底框保证可读）。"""
    out_path = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    vf = (f"scale={width}:{height}:force_original_aspect_ratio=increase,"
          f"crop={width}:{height}")
    font = find_font()
    with tempfile.TemporaryDirectory(prefix="puppy-cut-cover-") as tmp:
        if title:
            with open(os.path.join(tmp, "title.txt"), "w", encoding="utf-8") as f:
                f.write(title)
            size = max(36, width // 12)
            draw = (f"drawtext=textfile=title.txt:fontsize={size}"
                    f":fontcolor=white:x=(w-text_w)/2:y=h*0.62"
                    f":box=1:boxcolor=black@0.5:boxborderw=18")
            if font:
                draw += f":fontfile='{_escape_filter_path(font)}'"
            vf += "," + draw
        if subtitle:
            with open(os.path.join(tmp, "sub.txt"), "w", encoding="utf-8") as f:
                f.write(subtitle)
            size = max(24, width // 24)
            draw = (f"drawtext=textfile=sub.txt:fontsize={size}"
                    f":fontcolor=white:x=(w-text_w)/2:y=h*0.62+{width // 10}"
                    f":box=1:boxcolor=black@0.5:boxborderw=12")
            if font:
                draw += f":fontfile='{_escape_filter_path(font)}'"
            vf += "," + draw
        run_ffmpeg(["-ss", f"{at:.3f}", "-i", os.path.abspath(source),
                    "-frames:v", "1", "-vf", vf, "-q:v", "2", out_path],
                   cwd=tmp)
    return out_path
