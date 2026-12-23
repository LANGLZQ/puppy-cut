"""小狗剪辑「代码生成视频」：场景脚本 JSON + 参数化模板 + 批量出片。

思路学 Remotion（Composition/Sequence/props 批量渲染）、Revideo/Motion
Canvas（场景序列）、editly/LeClap（声明式 JSON 编译到 ffmpeg）、Manim
（数据图表动画）；实现全部自写，只借系统 ffmpeg，不引入浏览器/React 运行时，
因此无水印、无会员、离线可用。动画是时间的纯函数：标题淡入/上滑、柱状图
逐帧长高都写成 ffmpeg 表达式，同一脚本+参数每次渲染结果一致。

脚本示例见 README 与 examples/genvideo-demo.json。
"""
from __future__ import annotations

import copy
import csv
import json
import math
import os
import re
import tempfile

from . import core

SCENE_TYPES = ("title", "subtitle", "image", "chart")
_TYPE_ALIASES = {"标题": "title", "字幕": "subtitle", "图片": "image",
                 "图表": "chart", "柱状图": "chart", "text": "subtitle"}
POSITIONS = ("center", "top", "bottom")
ANIMATIONS = ("none", "fade", "slide_up", "pop")
_NAMED_COLORS = {
    "white": "#ffffff", "black": "#000000", "red": "#ff3b30",
    "orange": "#ff9500", "yellow": "#ffcc00", "green": "#34c759",
    "blue": "#0a84ff", "purple": "#bf5af2", "pink": "#ff375f",
    "gray": "#8e8e93", "grey": "#8e8e93",
}
_TOP_KEYS = {"name", "width", "height", "fps", "background", "scenes",
             "audio", "audio_volume",
             "duration"}  # duration 是规范化后算出的总时长，允许回喂校验
_SCENE_KEYS = {"type", "duration", "background", "title", "subtitle",
               "text", "image", "caption", "chart", "style", "animation",
               "image_fit"}
_STYLE_KEYS = {"color", "subtitle_color", "accent", "font_size",
               "subtitle_size", "position", "x", "y", "bar_color",
               "bar_colors", "box"}
_CHART_KEYS = {"kind", "title", "data", "labels", "values", "unit"}
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")


class ScriptError(ValueError):
    """场景脚本写错了（消息面向用户，指出第几个场景哪个字段）。"""


# ---------------- 基础校验工具 ----------------

def normalize_color(value, where: str = "颜色") -> str:
    if not isinstance(value, str):
        raise ScriptError(f"{where}要是颜色字符串，如 \"#ffb020\"，收到 {value!r}")
    v = value.strip().lower()
    if v in _NAMED_COLORS:
        return _NAMED_COLORS[v]
    if _HEX_RE.match(v):
        return v
    raise ScriptError(
        f"{where} {value!r} 不是合法颜色，请用 #RRGGBB（如 #ffb020）"
        f"或常用英文色名（{', '.join(sorted(_NAMED_COLORS))}）")


def _ffmpeg_color(hex_color: str) -> str:
    return "0x" + hex_color[1:]


def _num(value, where: str, lo: float, hi: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        # CSV/命令行参数常是字符串，允许纯数字字符串
        try:
            value = float(str(value).strip())
        except (TypeError, ValueError):
            raise ScriptError(f"{where}要是数字，收到 {value!r}") from None
    value = float(value)
    if not math.isfinite(value) or not (lo <= value <= hi):
        raise ScriptError(f"{where}要在 {lo}~{hi} 之间，收到 {value}")
    return value


def _text(value, where: str, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        value = str(value)
    value = value.strip()
    if required and not value:
        raise ScriptError(f"{where}不能为空")
    if len(value) > 500:
        raise ScriptError(f"{where}太长（最多 500 字）")
    return value


def _check_unknown(obj: dict, allowed: set, where: str) -> None:
    extra = sorted(set(obj) - allowed)
    if extra:
        raise ScriptError(
            f"{where}有不认识的字段 {extra}（是不是拼写错了？）"
            f"可用字段：{', '.join(sorted(allowed))}")


def wrap_text(text: str, font_size: float, max_width: float) -> str:
    """按估算字宽折行（中文≈1 字宽，西文≈0.55），drawtext 本身不折行。"""
    if not text:
        return text
    units_per_line = max(4.0, max_width / max(font_size, 1.0))
    lines: list[str] = []
    for para in text.split("\n"):
        line, width = "", 0.0
        for ch in para:
            w = 1.0 if ord(ch) > 0x2E7F else 0.55
            if line and width + w > units_per_line:
                lines.append(line)
                line, width = ch, w
            else:
                line += ch
                width += w
        lines.append(line)
    return "\n".join(lines)


# ---------------- 脚本校验/规范化 ----------------

def _validate_chart(raw, where: str) -> dict:
    if not isinstance(raw, dict):
        raise ScriptError(f"{where}.chart 要是对象，含 data 或 labels+values")
    _check_unknown(raw, _CHART_KEYS, f"{where}.chart")
    kind = str(raw.get("kind", "bar")).strip().lower()
    if kind not in ("bar", "柱状图"):
        raise ScriptError(f"{where}.chart.kind 目前只支持 bar（柱状图），收到 {kind!r}")
    data: list[dict] = []
    if raw.get("data") is not None:
        if not isinstance(raw["data"], list):
            raise ScriptError(f"{where}.chart.data 要是列表，如 "
                              "[{\"label\": \"一月\", \"value\": 12}]")
        for i, item in enumerate(raw["data"]):
            if isinstance(item, dict):
                label = _text(item.get("label", f"项{i + 1}"),
                              f"{where}.chart.data[{i}].label", required=True)
                value = _num(item.get("value"), f"{where}.chart.data[{i}].value",
                             0, 1e12)
                entry = {"label": label, "value": value}
                if item.get("color"):
                    entry["color"] = normalize_color(
                        item["color"], f"{where}.chart.data[{i}].color")
            else:  # 纯数字列表
                entry = {"label": f"项{i + 1}",
                         "value": _num(item, f"{where}.chart.data[{i}]", 0, 1e12)}
            data.append(entry)
    elif raw.get("labels") is not None or raw.get("values") is not None:
        labels, values = raw.get("labels"), raw.get("values")
        if isinstance(labels, str):
            labels = [s.strip() for s in re.split(r"[|;；]", labels) if s.strip()]
        if isinstance(values, str):
            values = [s.strip() for s in re.split(r"[|;；,，]", values) if s.strip()]
        if not isinstance(labels, list) or not isinstance(values, list) \
                or len(labels) != len(values) or not labels:
            raise ScriptError(f"{where}.chart 的 labels 与 values 要等长且非空"
                              "（列表，或用 | 分隔的字符串）")
        data = [{"label": _text(lab, f"{where}.chart.labels", required=True),
                 "value": _num(v, f"{where}.chart.values", 0, 1e12)}
                for lab, v in zip(labels, values)]
    if not data:
        raise ScriptError(f"{where}是图表场景，但 chart 里没有数据"
                          "（给 data，或 labels+values）")
    if len(data) > 12:
        raise ScriptError(f"{where}.chart 最多 12 根柱子，收到 {len(data)}")
    if max(d["value"] for d in data) <= 0:
        raise ScriptError(f"{where}.chart 的数值不能全是 0")
    return {"kind": "bar", "title": _text(raw.get("title", ""), f"{where}.chart.title"),
            "unit": _text(raw.get("unit", ""), f"{where}.chart.unit"),
            "data": data}


def _validate_scene(raw, idx: int, default_bg: str,
                    base_dir: str | None, check_files: bool) -> dict:
    where = f"第 {idx + 1} 个场景"
    if not isinstance(raw, dict):
        raise ScriptError(f"{where}要是对象 {{...}}，收到 {type(raw).__name__}")
    _check_unknown(raw, _SCENE_KEYS, where)
    stype = str(raw.get("type", "title")).strip()
    stype = _TYPE_ALIASES.get(stype, stype.lower())
    if stype not in SCENE_TYPES:
        raise ScriptError(f"{where}.type {raw.get('type')!r} 不支持，"
                          f"可选：{', '.join(SCENE_TYPES)}（标题/字幕/图片/图表）")
    style_raw = raw.get("style") or {}
    if not isinstance(style_raw, dict):
        raise ScriptError(f"{where}.style 要是对象")
    _check_unknown(style_raw, _STYLE_KEYS, f"{where}.style")
    position = str(style_raw.get("position", "center")).strip().lower()
    if position not in POSITIONS:
        raise ScriptError(f"{where}.style.position 可选 {POSITIONS}，收到 {position!r}")
    style = {
        "color": normalize_color(style_raw.get("color", "#ffffff"),
                                 f"{where}.style.color"),
        "subtitle_color": normalize_color(
            style_raw.get("subtitle_color", "#d8d8e0"),
            f"{where}.style.subtitle_color"),
        "accent": normalize_color(style_raw.get("accent", "#ffb020"),
                                  f"{where}.style.accent"),
        "font_size": _num(style_raw.get("font_size", 84),
                          f"{where}.style.font_size", 12, 240),
        "subtitle_size": _num(style_raw.get("subtitle_size", 40),
                              f"{where}.style.subtitle_size", 10, 160),
        "position": position,
        "box": bool(style_raw.get("box", stype in ("image", "subtitle"))),
    }
    for axis in ("x", "y"):
        if style_raw.get(axis) is not None:
            style[axis] = _num(style_raw[axis], f"{where}.style.{axis}", 0, 1)
    if style_raw.get("bar_color"):
        style["bar_color"] = normalize_color(style_raw["bar_color"],
                                             f"{where}.style.bar_color")
    if style_raw.get("bar_colors"):
        colors = style_raw["bar_colors"]
        if isinstance(colors, str):
            colors = [s.strip() for s in re.split(r"[|;；,，]", colors) if s.strip()]
        if not isinstance(colors, list) or not colors:
            raise ScriptError(f"{where}.style.bar_colors 要是颜色列表")
        style["bar_colors"] = [normalize_color(c, f"{where}.style.bar_colors")
                               for c in colors]
    animation = str(raw.get("animation", "fade")).strip().lower()
    if animation not in ANIMATIONS:
        raise ScriptError(f"{where}.animation 可选 {ANIMATIONS}，收到 {animation!r}")
    scene = {
        "type": stype,
        "duration": _num(raw.get("duration", 3.0), f"{where}.duration", 0.2, 120),
        "background": normalize_color(raw.get("background", default_bg),
                                      f"{where}.background"),
        "title": _text(raw.get("title", ""), f"{where}.title"),
        "subtitle": _text(raw.get("subtitle", ""), f"{where}.subtitle"),
        "text": _text(raw.get("text", ""), f"{where}.text"),
        "caption": _text(raw.get("caption", ""), f"{where}.caption"),
        "animation": animation,
        "style": style,
    }
    if stype == "title" and not scene["title"]:
        raise ScriptError(f"{where}是标题场景，必须给 title")
    if stype == "subtitle" and not (scene["text"] or scene["subtitle"]
                                    or scene["title"]):
        raise ScriptError(f"{where}是字幕场景，必须给 text（或 subtitle）")
    if stype == "image":
        image = _text(raw.get("image", ""), f"{where}.image", required=True)
        if base_dir and not os.path.isabs(image):
            image = os.path.join(base_dir, image)
        if check_files and not os.path.exists(image):
            raise ScriptError(f"{where}的图片不存在：{image}")
        fit = str(raw.get("image_fit", "fill")).strip().lower()
        if fit not in ("fill", "fit"):
            raise ScriptError(f"{where}.image_fit 可选 fill（裁剪填满）/fit（完整显示）")
        scene["image"] = image
        scene["image_fit"] = fit
    if stype == "chart":
        scene["chart"] = _validate_chart(raw.get("chart"), where)
        if not scene["title"]:
            scene["title"] = scene["chart"]["title"]
    return scene


def validate_script(script, base_dir: str | None = None,
                    check_files: bool = False) -> dict:
    """校验并规范化场景脚本（补默认值），写错时抛 ScriptError 说明位置。"""
    if not isinstance(script, dict):
        raise ScriptError("场景脚本要是 JSON 对象，含 scenes 列表")
    _check_unknown(script, _TOP_KEYS, "脚本")
    width = int(_num(script.get("width", 1080), "脚本.width", 64, 3840))
    height = int(_num(script.get("height", 1920), "脚本.height", 64, 3840))
    if width % 2 or height % 2:
        raise ScriptError(f"脚本宽高要是偶数（H.264 要求），收到 {width}x{height}")
    fps = int(_num(script.get("fps", 30), "脚本.fps", 1, 60))
    background = normalize_color(script.get("background", "#14141c"),
                                 "脚本.background")
    scenes_raw = script.get("scenes")
    if not isinstance(scenes_raw, list) or not scenes_raw:
        raise ScriptError("脚本.scenes 要是非空列表，每项是一个场景")
    if len(scenes_raw) > 100:
        raise ScriptError(f"脚本最多 100 个场景，收到 {len(scenes_raw)}")
    scenes = [_validate_scene(s, i, background, base_dir, check_files)
              for i, s in enumerate(scenes_raw)]
    total = sum(s["duration"] for s in scenes)
    if total > 600:
        raise ScriptError(f"脚本总时长 {total:.1f}s 超过上限 600s")
    out = {"name": _text(script.get("name", "代码生成视频"), "脚本.name"),
           "width": width, "height": height, "fps": fps,
           "background": background, "scenes": scenes,
           "duration": round(total, 3)}
    if script.get("audio"):
        audio = _text(script["audio"], "脚本.audio", required=True)
        if base_dir and not os.path.isabs(audio):
            audio = os.path.join(base_dir, audio)
        if check_files and not os.path.exists(audio):
            raise ScriptError(f"背景音乐不存在：{audio}")
        out["audio"] = audio
        out["audio_volume"] = _num(script.get("audio_volume", 0.5),
                                   "脚本.audio_volume", 0, 2)
    return out


def load_script(path: str) -> dict:
    if not os.path.exists(path):
        raise FileNotFoundError(f"场景脚本不存在：{path}")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        raise ScriptError(f"场景脚本不是合法 JSON（{path}）：{e}") from None
    return validate_script(data, base_dir=os.path.dirname(os.path.abspath(path)),
                           check_files=True)


def apply_params(script, params: dict):
    """把脚本里的 {{参数名}} 占位符换成参数值（整串占位符保留原类型）。"""
    if not isinstance(params, dict):
        raise ScriptError("参数要是对象 {名称: 值}")
    missing: set[str] = set()

    def sub(value):
        if isinstance(value, str):
            whole = _PLACEHOLDER_RE.fullmatch(value.strip())
            if whole:
                key = whole.group(1)
                if key not in params:
                    missing.add(key)
                    return value
                return copy.deepcopy(params[key])

            def repl(m):
                if m.group(1) not in params:
                    missing.add(m.group(1))
                    return m.group(0)
                return str(params[m.group(1)])
            return _PLACEHOLDER_RE.sub(repl, value)
        if isinstance(value, list):
            return [sub(v) for v in value]
        if isinstance(value, dict):
            return {k: sub(v) for k, v in value.items()}
        return value

    result = sub(copy.deepcopy(script))
    if missing:
        raise ScriptError(f"脚本需要参数 {sorted(missing)}，但没给"
                          "（检查参数表列名/键名）")
    return result


# ---------------- 内置模板库 ----------------
# 每个模板 = 参数默认值 + 把参数拼成场景脚本的函数（自写版式）。

def _tpl_vertical_title(p):
    return {"name": p["title"], "width": 1080, "height": 1920,
            "background": p["background"], "scenes": [
                {"type": "title", "duration": p["duration"],
                 "title": p["title"], "subtitle": p["subtitle"],
                 "animation": "slide_up",
                 "style": {"color": p["color"], "accent": p["accent"],
                           "font_size": p["font_size"],
                           "subtitle_size": 44, "position": "center"}}]}


def _tpl_horizontal_title(p):
    return {"name": p["title"], "width": 1920, "height": 1080,
            "background": p["background"], "scenes": [
                {"type": "title", "duration": p["duration"],
                 "title": p["title"], "subtitle": p["subtitle"],
                 "animation": "fade",
                 "style": {"color": p["color"], "accent": p["accent"],
                           "font_size": p["font_size"],
                           "subtitle_size": 40, "position": "center"}}]}


def _tpl_data_chart(p):
    return {"name": p["title"], "width": 1920, "height": 1080,
            "background": p["background"], "scenes": [
                {"type": "chart", "duration": p["duration"],
                 "title": p["title"], "animation": "fade",
                 "chart": {"kind": "bar", "labels": p["labels"],
                           "values": p["values"], "unit": p["unit"]},
                 "style": {"color": p["color"], "accent": p["accent"],
                           "bar_color": p["accent"], "font_size": 64,
                           "subtitle_size": 34}}]}


def _tpl_vertical_chart(p):
    script = _tpl_data_chart(p)
    script["width"], script["height"] = 1080, 1920
    return script


def _tpl_product_card(p):
    scenes = []
    if p.get("image"):
        scenes.append({"type": "image", "duration": p["duration"],
                       "image": p["image"], "caption": p["title"],
                       "subtitle": p["subtitle"], "animation": "fade",
                       "style": {"color": p["color"], "accent": p["accent"],
                                 "font_size": 72, "subtitle_size": 40,
                                 "position": "bottom"}})
    else:
        scenes.append({"type": "title", "duration": p["duration"],
                       "title": p["title"], "subtitle": p["subtitle"],
                       "animation": "pop",
                       "style": {"color": p["color"], "accent": p["accent"],
                                 "font_size": 96, "subtitle_size": 44,
                                 "position": "center"}})
    return {"name": p["title"], "width": 1080, "height": 1920,
            "background": p["background"], "scenes": scenes}


def _tpl_quote(p):
    return {"name": "金句", "width": 1080, "height": 1920,
            "background": p["background"], "scenes": [
                {"type": "subtitle", "duration": p["duration"],
                 "text": p["text"], "subtitle": p["author"],
                 "animation": "fade",
                 "style": {"color": p["color"], "accent": p["accent"],
                           "font_size": p["font_size"], "subtitle_size": 38,
                           "position": "center", "box": False}}]}


def _tpl_intro_outro(p):
    return {"name": p["title"], "width": 1080, "height": 1920,
            "background": p["background"], "scenes": [
                {"type": "title", "duration": 2.5, "title": p["title"],
                 "subtitle": p["subtitle"], "animation": "slide_up",
                 "style": {"color": p["color"], "accent": p["accent"],
                           "font_size": 92, "subtitle_size": 42}},
                {"type": "chart", "duration": p["duration"],
                 "title": p["chart_title"], "animation": "fade",
                 "chart": {"kind": "bar", "labels": p["labels"],
                           "values": p["values"], "unit": p["unit"]},
                 "style": {"color": p["color"], "accent": p["accent"],
                           "bar_color": p["accent"], "font_size": 60,
                           "subtitle_size": 34}},
                {"type": "subtitle", "duration": 2.5, "text": p["ending"],
                 "animation": "fade",
                 "style": {"color": p["color"], "accent": p["accent"],
                           "font_size": 64, "position": "center",
                           "box": False}}]}


_COMMON = {"background": "#14141c", "color": "#ffffff", "accent": "#ffb020",
           "duration": 3.0}
TEMPLATES = {
    "vertical-title": {
        "label": "竖屏大标题", "orientation": "竖屏 1080x1920",
        "description": "抖音/视频号片头：大标题+副标题上滑入场",
        "params": {**_COMMON, "title": "小狗剪辑", "subtitle": "代码生成视频",
                   "font_size": 110}, "build": _tpl_vertical_title},
    "horizontal-title": {
        "label": "横屏片头", "orientation": "横屏 1920x1080",
        "description": "B站/YouTube 片头：标题淡入+强调色横线",
        "params": {**_COMMON, "title": "小狗剪辑", "subtitle": "代码生成视频",
                   "font_size": 96}, "build": _tpl_horizontal_title},
    "data-chart": {
        "label": "横屏数据柱状图", "orientation": "横屏 1920x1080",
        "description": "柱子逐帧长高的数据动画（labels/values 用 | 分隔）",
        "params": {**_COMMON, "duration": 4.0, "title": "本月数据",
                   "labels": "一月|二月|三月|四月", "values": "12|19|15|26",
                   "unit": ""}, "build": _tpl_data_chart},
    "vertical-chart": {
        "label": "竖屏数据柱状图", "orientation": "竖屏 1080x1920",
        "description": "竖屏版数据动画，适合口播配图",
        "params": {**_COMMON, "duration": 4.0, "title": "本月数据",
                   "labels": "一月|二月|三月|四月", "values": "12|19|15|26",
                   "unit": ""}, "build": _tpl_vertical_chart},
    "product-card": {
        "label": "竖屏图文卡", "orientation": "竖屏 1080x1920",
        "description": "图片全屏+底部标题（不给 image 时退化为大标题卡）",
        "params": {**_COMMON, "title": "新品上市", "subtitle": "限时优惠",
                   "image": ""}, "build": _tpl_product_card},
    "quote": {
        "label": "竖屏金句字幕", "orientation": "竖屏 1080x1920",
        "description": "居中大字幕+作者，适合金句/口播字幕卡",
        "params": {**_COMMON, "text": "把重复的剪辑交给代码",
                   "author": "—— 小狗剪辑", "font_size": 72},
        "build": _tpl_quote},
    "intro-chart-outro": {
        "label": "片头+图表+片尾", "orientation": "竖屏 1080x1920",
        "description": "三场景序列：标题→柱状图动画→结束语",
        "params": {**_COMMON, "duration": 4.0, "title": "本周汇报",
                   "subtitle": "数据一览", "chart_title": "访问量",
                   "labels": "周一|周二|周三|周四|周五",
                   "values": "30|45|38|60|52", "unit": "次",
                   "ending": "感谢观看"}, "build": _tpl_intro_outro},
}


def list_templates() -> list[dict]:
    return [{"id": tid, "label": t["label"], "orientation": t["orientation"],
             "description": t["description"],
             "params": copy.deepcopy(t["params"])}
            for tid, t in TEMPLATES.items()]


def _coerce_param(key: str, value, default):
    """CSV/命令行来的字符串按默认值类型转换（数字转数字）。"""
    if isinstance(default, bool):
        return str(value).strip().lower() in ("1", "true", "yes", "是")
    if isinstance(default, (int, float)) and not isinstance(value, (int, float)):
        return _num(value, f"参数 {key}", -1e12, 1e12)
    return value


def build_script_from_template(template_id: str, params: dict | None = None,
                               base_dir: str | None = None) -> dict:
    tpl = TEMPLATES.get(template_id)
    if tpl is None:
        # 允许用中文标签找模板
        for tid, t in TEMPLATES.items():
            if t["label"] == template_id:
                template_id, tpl = tid, t
                break
    if tpl is None:
        raise ScriptError(f"没有模板 {template_id!r}，可选："
                          + "、".join(f"{k}（{v['label']}）"
                                      for k, v in TEMPLATES.items()))
    merged = copy.deepcopy(tpl["params"])
    for key, value in (params or {}).items():
        if key in ("output", "name"):  # 批量时给输出文件命名，不进模板
            continue
        if key not in merged:
            raise ScriptError(
                f"模板 {template_id} 没有参数 {key!r}，可用参数："
                f"{', '.join(merged)}")
        merged[key] = _coerce_param(key, value, merged[key])
    script = tpl["build"](merged)
    return validate_script(script, base_dir=base_dir, check_files=False)


# ---------------- 批量生成 ----------------

def load_batch_params(path: str) -> list[dict]:
    """读批量参数：JSON 列表 / {\"items\": [...]} / CSV（首行列名=参数名）。"""
    if not os.path.exists(path):
        raise FileNotFoundError(f"批量参数文件不存在：{path}")
    if path.lower().endswith(".csv"):
        with open(path, encoding="utf-8-sig", newline="") as f:
            rows = [{k.strip(): (v.strip() if isinstance(v, str) else v)
                     for k, v in row.items() if k}
                    for row in csv.DictReader(f)]
        rows = [r for r in rows if any(str(v).strip() for v in r.values())]
    else:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except json.JSONDecodeError as e:
            raise ScriptError(f"批量参数不是合法 JSON（{path}）：{e}") from None
        rows = data.get("items") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            raise ScriptError("批量参数 JSON 要是列表，或 {\"items\": [ {...}, ... ]}")
    if not rows:
        raise ScriptError(f"批量参数是空的：{path}")
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ScriptError(f"批量参数第 {i + 1} 项要是对象，收到 {row!r}")
    return rows


def _slug(text: str, fallback: str) -> str:
    slug = re.sub(r"[^\w\-]+", "_", str(text).strip(), flags=re.UNICODE)
    slug = slug.strip("_")[:60]
    return slug or fallback


def build_batch_jobs(template_or_script, rows: list[dict], out_dir: str,
                     base_dir: str | None = None) -> list[dict]:
    """同模板/同脚本 + 多组参数 → 任务列表（不渲染，可先检查再出片）。

    template_or_script：内置模板 id，或带 {{占位符}} 的场景脚本 dict。
    每行可用 output/name 指定输出文件名（不带扩展名也行）。
    """
    jobs, used = [], set()
    for i, row in enumerate(rows):
        if isinstance(template_or_script, dict):
            script = validate_script(apply_params(template_or_script, row),
                                     base_dir=base_dir, check_files=False)
        else:
            script = build_script_from_template(str(template_or_script), row,
                                                base_dir=base_dir)
        raw_name = row.get("output") or row.get("name") \
            or row.get("title") or row.get("text") or f"video_{i + 1}"
        name = _slug(os.path.splitext(str(raw_name))[0], f"video_{i + 1}")
        candidate, n = name, 2
        while candidate in used:
            candidate = f"{name}_{n}"
            n += 1
        used.add(candidate)
        jobs.append({"index": i, "params": dict(row), "script": script,
                     "out_path": os.path.join(out_dir, candidate + ".mp4")})
    return jobs


# ---------------- ffmpeg 渲染 ----------------

def _alpha_expr(duration: float, animation: str) -> str:
    if animation == "none":
        return "1"
    fade = min(0.45, duration / 3)
    return (f"if(lt(t,{fade:.3f}),t/{fade:.3f},"
            f"if(gt(t,{duration - fade:.3f}),({duration:.3f}-t)/{fade:.3f},1))")


def _drawtext(side_files: dict, tag: str, text: str, size: float,
              color: str, x_expr: str, y_expr: str, duration: float,
              animation: str, box: bool, font: str | None,
              wrap_width: float) -> str:
    fname = f"{tag}.txt"
    side_files[fname] = wrap_text(text, size, wrap_width)
    draw = (f"drawtext=textfile={fname}:fontsize={size:.1f}"
            f":fontcolor={_ffmpeg_color(color)}:x={x_expr}:y={y_expr}"
            f":line_spacing={max(4, int(size * 0.25))}"
            f":alpha='{_alpha_expr(duration, animation)}'")
    if font:
        draw += f":fontfile='{core._escape_filter_path(font)}'"
    if box:
        draw += ":box=1:boxcolor=black@0.45:boxborderw=14"
    return draw


def build_render_args(script: dict, out_path: str,
                      width: int | None = None, height: int | None = None,
                      fps: int | None = None, crf: int = 20,
                      preset: str = "medium") -> tuple[list[str], dict]:
    """构建 (ffmpeg 参数[不含 exe], 附带文本文件{相对名: 内容})。

    width/height 可等比缩小快速预览/测试（如竖屏 270x480）。
    字号以 1080 短边为基准随分辨率等比缩放。
    """
    script = validate_script(script, check_files=False)
    W = int(width or script["width"])
    H = int(height or script["height"])
    if W % 2 or H % 2 or W < 64 or H < 64:
        raise ScriptError(f"输出宽高要是 ≥64 的偶数，收到 {W}x{H}")
    fps = int(fps or script["fps"])
    scale = min(W, H) / 1080.0
    font = core.find_font()
    inputs: list[tuple[list[str], str]] = []
    chains: list[str] = []
    side_files: dict[str, str] = {}
    scene_labels: list[str] = []

    for i, scene in enumerate(script["scenes"]):
        dur = scene["duration"]
        style = scene["style"]
        anim = scene["animation"]
        bg = _ffmpeg_color(scene["background"])
        cur = f"s{i}bg"
        chains.append(f"color=c={bg}:s={W}x{H}:r={fps}:d={dur:.3f},"
                      f"format=yuv420p,setsar=1[{cur}]")
        step = 0

        def chain(filter_str: str) -> None:
            nonlocal cur, step
            nxt = f"s{i}_{step}"
            step += 1
            chains.append(f"[{cur}]{filter_str}[{nxt}]")
            cur = nxt

        # 图片场景：图片铺满/完整显示在背景上
        if scene["type"] == "image":
            idx = len(inputs)
            inputs.append((["-loop", "1", "-framerate", str(fps),
                            "-t", f"{dur:.3f}"], scene["image"]))
            if scene.get("image_fit", "fill") == "fill":
                img_scale = (f"scale={W}:{H}:force_original_aspect_ratio=increase,"
                             f"crop={W}:{H}")
            else:
                img_scale = (f"scale={W}:{H}:force_original_aspect_ratio=decrease")
            chains.append(f"[{idx}:v]{img_scale},fps={fps},setsar=1,"
                          f"format=yuv420p[s{i}img]")
            # overlay 是双输入：chain 拼出的 [cur][img]overlay... 正好合法
            chain(f"[s{i}img]overlay=(W-w)/2:(H-h)/2:eof_action=pass")

        # 图表场景：柱子逐帧长高（scale eval=frame + 时间表达式）
        if scene["type"] == "chart":
            data = scene["chart"]["data"]
            unit = scene["chart"]["unit"]
            margin_x = int(W * 0.09)
            baseline = int(H * 0.80)
            top = int(H * 0.26)
            chart_w = W - 2 * margin_x
            slot = chart_w / len(data)
            bar_w = max(8, int(slot * 0.58))
            max_h = baseline - top
            max_val = max(d["value"] for d in data)
            anim_dur = max(0.3, min(dur * 0.65, 2.2))
            palette = style.get("bar_colors") or [
                style.get("bar_color", style["accent"])]
            label_size = max(12.0, style["subtitle_size"] * scale)
            # 轴线
            chain(f"drawbox=x={margin_x}:y={baseline}:w={chart_w}:h=3"
                  f":color=white@0.55:t=fill")
            for j, entry in enumerate(data):
                frac = entry["value"] / max_val
                final_h = max(4, int(max_h * frac))
                color = entry.get("color") or palette[j % len(palette)]
                x = int(margin_x + slot * j + (slot - bar_w) / 2)
                # ease-out 进度 p(t)，柱高 = final_h * p
                prog = (f"(1-pow(1-clip(t/{anim_dur:.3f},0,1),2))")
                # 注意：柱体链里不能加 format=yuv420p，实测会让
                # scale eval=frame 的逐帧高度表达式失效（柱子不长高）
                chains.append(
                    f"color=c={_ffmpeg_color(color)}:s={bar_w}x{final_h}"
                    f":r={fps}:d={dur:.3f},"
                    f"scale=w={bar_w}:h='max(2,trunc({final_h}*{prog}/2)*2)'"
                    f":eval=frame[s{i}bar{j}]")
                nxt = f"s{i}_{step}"
                step += 1
                chains.append(f"[{cur}][s{i}bar{j}]overlay=x={x}"
                              f":y='{baseline}-h':eof_action=pass[{nxt}]")
                cur = nxt
                # 数值标签跟着柱顶走
                value_text = (f"{entry['value']:g}{unit}")
                chain(_drawtext(
                    side_files, f"s{i}v{j}", value_text, label_size,
                    style["color"], f"{x + bar_w / 2:.0f}-text_w/2",
                    f"'{baseline}-{final_h}*{prog}-{label_size + 10:.0f}'",
                    dur, "none", False, font, slot * 1.6))
                chain(_drawtext(
                    side_files, f"s{i}l{j}", entry["label"], label_size,
                    style["subtitle_color"], f"{x + bar_w / 2:.0f}-text_w/2",
                    str(baseline + 12), dur, anim, False, font, slot * 1.6))

        # 文字层：标题 / 副标题 / 字幕 / 图片说明
        title = scene["title"] if scene["type"] != "image" \
            else (scene["caption"] or scene["title"])
        subtitle = scene["subtitle"]
        body = scene["text"] if scene["type"] == "subtitle" else ""
        main_text = body or title
        font_size = max(12.0, style["font_size"] * scale)
        sub_size = max(10.0, style["subtitle_size"] * scale)
        if scene["type"] == "chart":
            # 图表标题固定在顶部
            if main_text:
                chain(_drawtext(side_files, f"s{i}title", main_text, font_size,
                                style["color"], "(w-text_w)/2",
                                str(int(H * 0.07)), dur, anim, False, font,
                                W * 0.88))
        elif main_text:
            pos = style["position"]
            if "y" in style:
                y_expr = f"{style['y']:.3f}*h-text_h/2"
            elif pos == "top":
                y_expr = str(int(H * 0.10))
            elif pos == "bottom":
                y_expr = f"h-text_h-{int(H * 0.16)}"
            else:
                y_expr = "(h-text_h)/2" if not subtitle else \
                    f"(h-text_h)/2-{int(sub_size * 0.9)}"
            if anim == "slide_up":
                offset = int(50 * scale) + 10
                y_expr = f"'({y_expr})+{offset}*(1-min(1,t/0.45))'"
            x_expr = (f"{style['x']:.3f}*w-text_w/2" if "x" in style
                      else "(w-text_w)/2")
            size_expr = font_size
            draw = _drawtext(side_files, f"s{i}title", main_text, size_expr,
                             style["color"], x_expr, y_expr, dur, anim,
                             style["box"], font, W * 0.88)
            if anim == "pop":
                draw = draw.replace(
                    f"fontsize={size_expr:.1f}",
                    f"fontsize='{size_expr:.1f}*(0.6+0.4*min(1,t/0.35))'")
            chain(draw)
            # 强调色横线（标题场景的版式点缀）
            if scene["type"] == "title" and pos == "center" and "y" not in style:
                line_w = int(W * 0.16)
                line_y = int(H / 2 + font_size * 0.85)
                if subtitle:
                    line_y = int(H / 2 + font_size * 0.55)
                chain(f"drawbox=x={(W - line_w) // 2}:y={line_y}:w={line_w}"
                      f":h={max(3, int(8 * scale))}"
                      f":color={_ffmpeg_color(style['accent'])}:t=fill")
            if subtitle:
                if pos == "bottom":
                    sub_y = f"h-text_h-{int(H * 0.07)}"
                elif pos == "top":
                    sub_y = str(int(H * 0.10 + font_size * 1.5))
                else:
                    sub_y = f"h/2+{int(font_size * 0.95)}"
                chain(_drawtext(side_files, f"s{i}sub", subtitle, sub_size,
                                style["subtitle_color"], "(w-text_w)/2",
                                sub_y, dur, anim, style["box"], font,
                                W * 0.88))
        chains.append(f"[{cur}]fps={fps},format=yuv420p,setsar=1[scene{i}]")
        scene_labels.append(f"scene{i}")

    total = script["duration"]
    if len(scene_labels) == 1:
        chains.append(f"[{scene_labels[0]}]null[vout]")
    else:
        joined = "".join(f"[{x}]" for x in scene_labels)
        chains.append(f"{joined}concat=n={len(scene_labels)}:v=1:a=0[vout]")
    if script.get("audio"):
        idx = len(inputs)
        inputs.append((["-stream_loop", "-1"], script["audio"]))
        fade_out_st = max(0.0, total - 1.0)
        chains.append(
            f"[{idx}:a]atrim=0:{total:.3f},asetpts=PTS-STARTPTS,"
            f"volume={script.get('audio_volume', 0.5):.3f},"
            f"afade=t=out:st={fade_out_st:.3f}:d=1.0,aresample=48000,"
            f"aformat=sample_fmts=fltp:channel_layouts=stereo[aout]")
    else:
        chains.append(
            f"anullsrc=channel_layout=stereo:sample_rate=48000,"
            f"atrim=0:{total:.3f},asetpts=PTS-STARTPTS,"
            f"aformat=sample_fmts=fltp:channel_layouts=stereo[aout]")

    args: list[str] = []
    for opts, path in inputs:
        args += [*opts, "-i", path]
    args += ["-filter_complex", ";".join(chains),
             "-map", "[vout]", "-map", "[aout]",
             "-c:v", "libx264", "-preset", preset, "-pix_fmt", "yuv420p",
             "-crf", str(crf), "-r", str(fps),
             "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
             "-color_primaries", "bt709", "-color_trc", "bt709",
             "-colorspace", "bt709", "-movflags", "+faststart",
             os.path.abspath(out_path)]
    return args, side_files


def render_script(script: dict, out_path: str,
                  width: int | None = None, height: int | None = None,
                  fps: int | None = None, crf: int = 20,
                  preset: str = "medium") -> dict:
    """真渲染场景脚本为 MP4，返回 ffprobe 信息（含 path/duration/宽高）。"""
    script = validate_script(script, check_files=True)
    args, side_files = build_render_args(script, out_path, width, height,
                                         fps, crf, preset)
    out_path = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="puppy-cut-gen-") as tmp:
        for name, content in side_files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(content)
        core.run_ffmpeg(args, cwd=tmp)
    info = core.probe(out_path)
    info["script_name"] = script["name"]
    info["scenes"] = len(script["scenes"])
    return info


def render_template(template_id: str, params: dict | None, out_path: str,
                    **render_kw) -> dict:
    script = build_script_from_template(template_id, params)
    return render_script(script, out_path, **render_kw)


def render_batch(template_or_script, rows: list[dict], out_dir: str,
                 base_dir: str | None = None, **render_kw) -> list[dict]:
    """批量出片：逐个渲染，单个失败不拖垮整批，结果里如实标注 ok/error。"""
    os.makedirs(out_dir, exist_ok=True)
    jobs = build_batch_jobs(template_or_script, rows, out_dir, base_dir)
    results = []
    for job in jobs:
        try:
            info = render_script(job["script"], job["out_path"], **render_kw)
            results.append({"index": job["index"], "ok": True,
                            "out_path": job["out_path"], "info": info})
        except Exception as e:  # noqa: BLE001 - 批量要汇总每个结果
            results.append({"index": job["index"], "ok": False,
                            "out_path": job["out_path"], "error": str(e)})
    return results
