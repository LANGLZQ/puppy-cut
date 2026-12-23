"""动效时间线引擎（v1.3 新增，独立模块）。

思路借鉴（只学思路，实现自写）：
- cinetic（代码驱动动效/发布片）：动画是代码、成品可改、切点对齐节拍
  ——本模块给节拍网格 + 可导出再改的动效参数。
- Remotion interpolate()/spring()：动画是帧/时间的纯函数，多关键帧
  分段缓动、clamp 外推、物理弹簧（stiffness/damping/mass）。
- Motion Canvas：轨道+关键帧的时间线模型。
落地：缓动库（多项式/正弦/指数/回弹/弹性/弹跳/三次贝塞尔/弹簧）、
多属性关键帧轨道（x/y/scale/opacity/rotation 真插值）、多轨时间线
+stagger 错峰、入场/转场预设、导出到现有管线（画中画关键帧、
genvideo 场景脚本、ffmpeg 表达式）。纯标准库，采样确定性可复现。
"""
import math

PROPS = ("x", "y", "scale", "opacity", "rotation")
_DEFAULTS = {"x": 0.5, "y": 0.5, "scale": 1.0, "opacity": 1.0, "rotation": 0.0}

# ---------------- 缓动函数库 ----------------
def _clamp01(t):
    return max(0.0, min(1.0, float(t)))

def _back(t, s=1.70158):
    t = _clamp01(t)
    return 1 + (s + 1) * (t - 1) ** 3 + s * (t - 1) ** 2

def _bounce(t):
    t = _clamp01(t)
    n1, d1 = 7.5625, 2.75
    if t < 1 / d1:
        return n1 * t * t
    if t < 2 / d1:
        t -= 1.5 / d1; return n1 * t * t + 0.75
    if t < 2.5 / d1:
        t -= 2.25 / d1; return n1 * t * t + 0.9375
    t -= 2.625 / d1; return n1 * t * t + 0.984375

def _elastic(t):
    t = _clamp01(t)
    if t in (0.0, 1.0):
        return t
    return (2 ** (-10 * t)) * math.sin((t * 10 - 0.75) * (2 * math.pi / 3)) + 1

EASINGS = {
    "linear": lambda t: _clamp01(t),
    "ease_in_quad": lambda t: _clamp01(t) ** 2,
    "ease_out_quad": lambda t: 1 - (1 - _clamp01(t)) ** 2,
    "ease_in_out_quad": lambda t: (2 * t * t if t < 0.5
                                   else 1 - (-2 * t + 2) ** 2 / 2),
    "ease_in_cubic": lambda t: _clamp01(t) ** 3,
    "ease_out_cubic": lambda t: 1 - (1 - _clamp01(t)) ** 3,
    "ease_in_out_cubic": lambda t: (4 * t ** 3 if t < 0.5
                                    else 1 - (-2 * t + 2) ** 3 / 2),
    "ease_out_quart": lambda t: 1 - (1 - _clamp01(t)) ** 4,
    "ease_in_out_sine": lambda t: -(math.cos(math.pi * _clamp01(t)) - 1) / 2,
    "ease_out_expo": lambda t: 1.0 if t >= 1 else 1 - 2 ** (-10 * _clamp01(t)),
    "ease_out_circ": lambda t: math.sqrt(1 - (_clamp01(t) - 1) ** 2),
    "ease_out_back": _back,
    "ease_out_elastic": _elastic,
    "ease_out_bounce": _bounce,
    "step": lambda t: 0.0 if t < 1 else 1.0,
    # 与既有画中画关键帧缓动同名别名
    "ease_in": lambda t: _clamp01(t) ** 2,
    "ease_out": lambda t: 1 - (1 - _clamp01(t)) ** 3,
    "ease_in_out": lambda t: (4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2),
    "smooth": lambda t: t * t * (3 - 2 * t),
}

def cubic_bezier(x1, y1, x2, y2):
    """CSS cubic-bezier 缓动：牛顿迭代+二分求解 x(t)=进度。"""
    for v in (x1, x2):
        if not 0 <= v <= 1:
            raise ValueError("贝塞尔 x1/x2 必须在 0~1")
    def curve(a1, a2, t):
        return 3 * (1 - t) ** 2 * t * a1 + 3 * (1 - t) * t ** 2 * a2 + t ** 3
    def slope(a1, a2, t):
        return (3 * (1 - t) ** 2 * a1 + 6 * (1 - t) * t * (a2 - a1)
                + 3 * t ** 2 * (1 - a2))
    def ease(progress):
        p = _clamp01(progress)
        if p in (0.0, 1.0):
            return p
        t = p
        for _ in range(8):
            err = curve(x1, x2, t) - p
            if abs(err) < 1e-6:
                break
            d = slope(x1, x2, t)
            if abs(d) < 1e-6:
                break
            t -= err / d
        if abs(curve(x1, x2, t) - p) > 1e-4:  # 二分兜底
            lo, hi = 0.0, 1.0
            for _ in range(40):
                t = (lo + hi) / 2
                if curve(x1, x2, t) < p:
                    lo = t
                else:
                    hi = t
        return curve(y1, y2, t)
    return ease

def spring_value(t, stiffness=100.0, damping=10.0, mass=1.0):
    """物理弹簧 0->1（半隐式欧拉定步长积分，确定性）。
    damping 小=弹跳过冲，大=平滑落定（学 Remotion spring 配置语义）。"""
    if stiffness <= 0 or mass <= 0 or damping < 0:
        raise ValueError("弹簧 stiffness/mass 要为正，damping 不能为负")
    if t <= 0:
        return 0.0
    dt, x, v, elapsed = 1 / 240, 0.0, 0.0, 0.0
    while elapsed < t - 1e-12:
        step = min(dt, t - elapsed)
        force = -stiffness * (x - 1.0) - damping * v
        v += force / mass * step
        x += v * step
        elapsed += step
    return x

def spring_settle_time(stiffness=100.0, damping=10.0, mass=1.0,
                       threshold=0.001, max_t=10.0):
    t = 0.0
    while t < max_t:
        t += 1 / 60
        if abs(spring_value(t, stiffness, damping, mass) - 1) < threshold \
                and abs(spring_value(t + 0.25, stiffness, damping, mass) - 1) < threshold:
            return round(t, 3)
    return max_t

def get_easing(spec):
    """缓动规格 -> 函数。支持名称、('bezier',x1,y1,x2,y2)、
    ('spring',stiffness,damping,mass,时长秒)。"""
    if callable(spec):
        return spec
    if isinstance(spec, (list, tuple)):
        if spec and spec[0] == "bezier" and len(spec) == 5:
            return cubic_bezier(*[float(v) for v in spec[1:]])
        if spec and spec[0] == "spring" and len(spec) in (4, 5):
            k, c, m = (float(v) for v in spec[1:4])
            dur = float(spec[4]) if len(spec) == 5 else 1.0
            return lambda t: spring_value(_clamp01(t) * dur, k, c, m)
        raise ValueError(f"缓动规格不对：{spec!r}")
    if spec in EASINGS:
        return EASINGS[spec]
    raise ValueError(f"未知缓动 {spec!r}，可选 {sorted(EASINGS)} 或 bezier/spring 规格")

def interpolate(value, input_range, output_range, easing="linear",
                extrapolate="clamp"):
    """多关键帧插值（学 Remotion interpolate）：分段缓动可传列表。"""
    if len(input_range) != len(output_range) or len(input_range) < 2:
        raise ValueError("input_range/output_range 长度要相等且≥2")
    if any(b <= a for a, b in zip(input_range, input_range[1:])):
        raise ValueError("input_range 必须严格递增")
    easings = easing if isinstance(easing, (list, tuple)) and easing \
        and isinstance(easing[0], (str, list, tuple)) and easing[0] not in (
            "bezier", "spring") else [easing] * (len(input_range) - 1)
    if len(easings) != len(input_range) - 1:
        raise ValueError("分段缓动数量要等于关键帧段数")
    v = float(value)
    if v <= input_range[0]:
        if extrapolate == "clamp" or v == input_range[0]:
            return float(output_range[0])
        if extrapolate == "extend":
            slope = ((output_range[1] - output_range[0])
                     / (input_range[1] - input_range[0]))
            return output_range[0] + slope * (v - input_range[0])
        raise ValueError("extrapolate 可选 clamp/extend")
    if v >= input_range[-1]:
        if extrapolate == "clamp" or v == input_range[-1]:
            return float(output_range[-1])
        if extrapolate == "extend":
            slope = ((output_range[-1] - output_range[-2])
                     / (input_range[-1] - input_range[-2]))
            return output_range[-1] + slope * (v - input_range[-1])
        raise ValueError("extrapolate 可选 clamp/extend")
    for i in range(len(input_range) - 1):
        if input_range[i] <= v <= input_range[i + 1]:
            p = (v - input_range[i]) / (input_range[i + 1] - input_range[i])
            e = get_easing(easings[i])(p)
            return output_range[i] + (output_range[i + 1] - output_range[i]) * e
    raise AssertionError("unreachable")

# ---------------- 关键帧轨道与时间线 ----------------
class Track:
    """一条动效轨道：关键帧 [(t, {属性:值}, 到下一帧的缓动)]。"""
    def __init__(self, name="轨道", keyframes=None, offset=0.0):
        self.name, self.offset = name, float(offset)
        self.keyframes = []
        for kf in keyframes or []:
            self.add(*kf) if isinstance(kf, (list, tuple)) else self.add(
                kf["t"], {k: kf[k] for k in PROPS if k in kf},
                kf.get("easing", "linear"))

    def add(self, t, props, easing="linear"):
        if t < 0:
            raise ValueError("关键帧时间不能为负")
        unknown = set(props) - set(PROPS)
        if unknown:
            raise ValueError(f"未知动画属性 {unknown}，可选 {PROPS}")
        get_easing(easing)  # 提前校验
        self.keyframes.append({"t": float(t),
                               **{k: float(v) for k, v in props.items()},
                               "easing": easing})
        self.keyframes.sort(key=lambda k: k["t"])
        return self

    @property
    def duration(self):
        return max((k["t"] for k in self.keyframes), default=0.0)

    def sample(self, t):
        """采样 t 秒（轨道本地时间）-> 五属性 dict，真插值。"""
        local = float(t) - self.offset
        out = dict(_DEFAULTS)
        for prop in PROPS:
            points = [(k["t"], k[prop], k.get("easing", "linear"))
                      for k in self.keyframes if prop in k]
            if not points:
                continue
            if len(points) == 1 or local <= points[0][0]:
                out[prop] = points[0][1]
            elif local >= points[-1][0]:
                out[prop] = points[-1][1]
            else:
                out[prop] = interpolate(
                    local, [p[0] for p in points], [p[1] for p in points],
                    easing=[p[2] for p in points[:-1]])
        out["opacity"] = max(0.0, min(1.0, out["opacity"]))
        out["scale"] = max(0.01, out["scale"])
        return out

    def to_dict(self):
        return {"name": self.name, "offset": self.offset,
                "keyframes": [{**k, "easing": list(k["easing"])
                               if isinstance(k["easing"], tuple) else k["easing"]}
                              for k in self.keyframes]}

    @classmethod
    def from_dict(cls, data):
        return cls(data.get("name", "轨道"), data.get("keyframes", []),
                   data.get("offset", 0.0))

class Timeline:
    """多轨时间线：错峰 stagger、逐帧采样。"""
    def __init__(self, tracks=None, fps=30):
        self.tracks = list(tracks or [])
        self.fps = int(fps)

    @property
    def duration(self):
        return max((t.offset + t.duration for t in self.tracks), default=0.0)

    def add(self, track):
        self.tracks.append(track); return track

    def stagger(self, delay=0.12):
        """给各轨依次加错峰延迟（学 cinetic/Remotion 逐个入场）。"""
        for i, track in enumerate(self.tracks):
            track.offset += i * delay
        return self

    def sample(self, t):
        return {track.name: track.sample(t) for track in self.tracks}

    def sample_frames(self, fps=None):
        fps = fps or self.fps
        total = int(math.ceil(self.duration * fps))
        return [{"frame": i, "t": round(i / fps, 4),
                 "tracks": self.sample(i / fps)} for i in range(total + 1)]

    def to_dict(self):
        return {"fps": self.fps, "duration": round(self.duration, 3),
                "tracks": [t.to_dict() for t in self.tracks]}

# ---------------- 动效预设 ----------------
def _preset_track(name, duration):
    d = float(duration)
    specs = {
        "fade-up": [(0, {"y": 0.62, "opacity": 0}, "ease_out_cubic"),
                    (d, {"y": 0.5, "opacity": 1})],
        "fade-down": [(0, {"y": 0.38, "opacity": 0}, "ease_out_cubic"),
                      (d, {"y": 0.5, "opacity": 1})],
        "slide-left": [(0, {"x": 1.25, "opacity": 0}, "ease_out_quart"),
                       (d, {"x": 0.5, "opacity": 1})],
        "slide-right": [(0, {"x": -0.25, "opacity": 0}, "ease_out_quart"),
                        (d, {"x": 0.5, "opacity": 1})],
        "pop-spring": [(0, {"scale": 0.3, "opacity": 0},
                        ("spring", 170, 12, 1, d)),
                       (d, {"scale": 1.0, "opacity": 1})],
        "zoom-in": [(0, {"scale": 0.6, "opacity": 0}, "ease_out_expo"),
                    (d, {"scale": 1.0, "opacity": 1})],
        "spin-in": [(0, {"rotation": -90, "scale": 0.5, "opacity": 0},
                     "ease_out_back"),
                    (d, {"rotation": 0, "scale": 1.0, "opacity": 1})],
        "bounce-in": [(0, {"y": 0.15, "opacity": 0}, "ease_out_bounce"),
                      (d, {"y": 0.5, "opacity": 1})],
        "fade-in-out": [(0, {"opacity": 0}, "ease_in_out_sine"),
                        (d * 0.25, {"opacity": 1}, "linear"),
                        (d * 0.75, {"opacity": 1}, "ease_in_out_sine"),
                        (d, {"opacity": 0})],
        "ken-burns": [(0, {"scale": 1.0, "x": 0.46, "y": 0.5}, "ease_in_out_sine"),
                      (d, {"scale": 1.18, "x": 0.54, "y": 0.5})],
    }
    if name not in specs:
        raise ValueError(f"动效预设可选 {sorted(specs)}，收到 {name!r}")
    return Track(name, specs[name])

PRESET_LABELS = {"fade-up": "上浮淡入", "fade-down": "下落淡入",
                 "slide-left": "右侧滑入", "slide-right": "左侧滑入",
                 "pop-spring": "弹簧弹出", "zoom-in": "放大入场",
                 "spin-in": "旋转入场", "bounce-in": "弹跳落入",
                 "fade-in-out": "淡入淡出", "ken-burns": "缓慢推镜"}

def list_presets():
    return [{"id": k, "label": v} for k, v in PRESET_LABELS.items()]

def build_preset(name, duration=0.8):
    if duration <= 0:
        raise ValueError("预设时长要为正")
    return _preset_track(name, duration)

def build_stagger_timeline(names, duration=0.8, delay=0.12, fps=30):
    """多个元素依次入场的时间线（如标题/副标题/按钮错峰）。"""
    tl = Timeline([build_preset(n, duration) for n in names], fps=fps)
    for i, track in enumerate(tl.tracks):
        track.name = f"{names[i]}-{i + 1}"
    return tl.stagger(delay)

# ---------------- 节拍网格（cinetic 切点对齐音乐） ----------------
def beat_times(duration, bpm, offset=0.0):
    if bpm <= 0:
        raise ValueError("bpm 要为正")
    interval, times, t = 60.0 / bpm, [], float(offset)
    while t <= duration + 1e-9:
        times.append(round(t, 4)); t += interval
    return times

def snap_to_beat(t, bpm, offset=0.0):
    if bpm <= 0:
        raise ValueError("bpm 要为正")
    interval = 60.0 / bpm
    return round(offset + round((t - offset) / interval) * interval, 4)

# ---------------- 导出到现有渲染管线 ----------------
_CORE_EASING = {"linear": "linear", "ease_in": "ease_in",
                "ease_in_quad": "ease_in", "ease_in_cubic": "ease_in",
                "ease_out": "ease_out", "ease_out_quad": "ease_out",
                "ease_out_cubic": "ease_out", "ease_out_quart": "ease_out",
                "ease_out_expo": "ease_out", "ease_out_circ": "ease_out",
                "ease_in_out": "ease_in_out", "ease_in_out_quad": "ease_in_out",
                "ease_in_out_cubic": "ease_in_out",
                "ease_in_out_sine": "ease_in_out", "smooth": "smooth"}

def to_pip_keyframes(track, samples=12):
    """轨道 -> 画中画关键帧列表（兼容 core.add_keyframe）。
    复杂缓动（弹簧/贝塞尔/回弹）采样烘焙成多关键帧近似，不丢形状。"""
    complex_easing = any(not isinstance(k.get("easing", "linear"), str)
                         or k.get("easing") not in _CORE_EASING
                         for k in track.keyframes)
    if not complex_easing:
        out = []
        for k in track.keyframes:
            item = {"t": round(k["t"] + track.offset, 4),
                    "easing": _CORE_EASING.get(k.get("easing", "linear"), "linear")}
            for prop in ("x", "y", "scale", "opacity"):
                if prop in k:
                    item[prop] = k[prop]
            out.append(item)
        return out
    dur = track.duration or 1.0
    out = []
    for i in range(samples + 1):
        t = dur * i / samples
        s = track.sample(t + track.offset)
        out.append({"t": round(t + track.offset, 4), "x": round(s["x"], 4),
                    "y": round(s["y"], 4), "scale": round(s["scale"], 4),
                    "opacity": round(s["opacity"], 4), "easing": "linear"})
    return out

def apply_to_clip(clip, track):
    """把轨道写入画中画片段的关键帧（现有 ffmpeg 渲染管线直接可用）。"""
    from . import core
    if "in" not in clip or "out" not in clip:
        raise ValueError("画中画片段要含 in/out（起止秒），先用 core 建片段")
    clip["keyframes"] = []
    for kf in to_pip_keyframes(track):
        core.add_keyframe(clip, **kf)
    return clip

_SCENE_ANIMATION = {"fade-up": "slide_up", "fade-down": "slide_up",
                    "pop-spring": "pop", "zoom-in": "pop",
                    "bounce-in": "pop", "spin-in": "pop"}

def to_scene_script(timeline, title="标题", subtitle="", width=1080,
                    height=1920, fps=30, background="#14141c"):
    """时间线 -> genvideo 场景脚本（可 gen-render）+ 动效参数 sidecar。
    场景 animation 取最接近的内置动画，完整关键帧在 sidecar 里可再改。"""
    from . import genvideo
    scenes, motion_tracks = [], []
    for i, track in enumerate(timeline.tracks):
        preset = track.name.rsplit("-", 1)[0] if track.name.rsplit("-", 1)[-1].isdigit() \
            else track.name
        scenes.append({"type": "title" if i == 0 else "subtitle",
                       "duration": max(0.5, round(track.offset + track.duration, 3)),
                       "title": title if i == 0 else "",
                       "text": (subtitle or title) if i > 0 else "",
                       "subtitle": subtitle if i == 0 else "",
                       "animation": _SCENE_ANIMATION.get(preset, "fade"),
                       "style": {"position": "center"}})
        motion_tracks.append(track.to_dict())
    if not scenes:
        raise ValueError("时间线没有轨道")
    script = genvideo.validate_script(
        {"name": "动效时间线导出", "width": width, "height": height,
         "fps": fps, "background": background, "scenes": scenes})
    return {"script": script,
            "motion": {"fps": timeline.fps, "tracks": motion_tracks,
                       "note": "完整关键帧参数，改完可用 motion 模块重新采样/导出"}}

def ffmpeg_expr(track, prop, var="t", samples=16):
    """轨道某属性 -> ffmpeg 表达式（分段线性烘焙，任意缓动可渲染）。"""
    if prop not in PROPS:
        raise ValueError(f"属性可选 {PROPS}")
    dur = track.duration
    if dur <= 0:
        return f"{track.sample(track.offset)[prop]:.6f}"
    points = []
    for i in range(samples + 1):
        t = dur * i / samples
        points.append((t + track.offset, track.sample(t + track.offset)[prop]))
    expr = f"{points[-1][1]:.6f}"
    for (t0, v0), (t1, v1) in reversed(list(zip(points, points[1:]))):
        seg = (f"({v0:.6f}+({v1 - v0:.6f})*({var}-{t0:.4f})/{t1 - t0:.4f})"
               if t1 > t0 else f"{v0:.6f}")
        expr = f"if(lt({var},{t1:.4f}),{seg},{expr})"
    return expr
