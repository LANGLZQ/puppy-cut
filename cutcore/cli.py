"""小狗剪辑命令行。"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__
from . import core, genvideo, motion


def _show(info: dict) -> None:
    keep = {k: info[k] for k in
            ("path", "duration", "width", "height", "fps",
             "has_video", "has_audio", "video_codec", "audio_codec")
            if k in info}
    if "kept_segments" in info:
        keep["kept_segments"] = info["kept_segments"]
    print(json.dumps(keep, ensure_ascii=False, indent=2))


def _parse_params(pairs, params_json):
    params = {}
    if params_json:
        try:
            params.update(json.loads(params_json))
        except json.JSONDecodeError as e:
            raise ValueError(f"--params-json 不是合法 JSON：{e}") from None
        if not isinstance(params, dict):
            raise ValueError("--params-json 要是 JSON 对象")
    for pair in pairs or []:
        if "=" not in pair:
            raise ValueError(f"参数要写成 名称=值，收到 {pair!r}")
        key, value = pair.split("=", 1)
        params[key.strip()] = value
    return params


def _add_render_opts(q):
    q.add_argument("--width", type=int, help="输出宽（等比缩小可快速预览）")
    q.add_argument("--height", type=int)
    q.add_argument("--fps", type=int)
    q.add_argument("--crf", type=int, default=20)
    q.add_argument("--preset", default="medium",
                   help="x264 preset（ultrafast 最快）")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="puppy-cut", description="小狗剪辑：无广告无会员的视频剪辑")
    sub = p.add_subparsers(dest="cmd")

    sub.add_parser("gui", help="打开图形界面")
    sub.add_parser("version", help="版本号")

    q = sub.add_parser("info", help="看素材信息"); q.add_argument("file")
    q = sub.add_parser("trim", help="裁剪片段"); q.add_argument("file"); q.add_argument("out")
    q.add_argument("--start", type=float, default=0); q.add_argument("--end", type=float)
    q.add_argument("--lossless", action="store_true", help="流拷贝不重编码（快，切点在关键帧附近）")

    q = sub.add_parser("concat", help="拼接多个视频"); q.add_argument("out"); q.add_argument("files", nargs="+")
    q.add_argument("--transition", default="none", choices=core.TRANSITIONS)
    q.add_argument("--duration", type=float, default=0.5)
    q.add_argument("--aspect", default="16:9", choices=list(core.ASPECTS))

    q = sub.add_parser("speed", help="变速"); q.add_argument("file"); q.add_argument("out"); q.add_argument("speed", type=float)
    q = sub.add_parser("reverse", help="倒放"); q.add_argument("file"); q.add_argument("out")
    q = sub.add_parser("aspect", help="改画幅 16:9/9:16/1:1…"); q.add_argument("file"); q.add_argument("out")
    q.add_argument("aspect", choices=list(core.ASPECTS)); q.add_argument("--fit", default="pad", choices=["pad", "fill"])
    q = sub.add_parser("filter", help="滤镜调色"); q.add_argument("file"); q.add_argument("out")
    q.add_argument("name", choices=list(core.FILTER_PRESETS))
    q = sub.add_parser("text", help="加文字贴纸"); q.add_argument("file"); q.add_argument("out"); q.add_argument("text")
    q.add_argument("--start", type=float, default=0); q.add_argument("--duration", type=float, default=3)
    q.add_argument("--size", type=int, default=64)
    q.add_argument("--animation", default="none", choices=core.TEXT_ANIMATIONS,
                   help="文字入场动画 fade/slide_up/slide_down/pop")

    q = sub.add_parser("pip", help="画中画：把小视频/图片叠到主画面（可关键帧动画）")
    q.add_argument("file"); q.add_argument("overlay"); q.add_argument("out")
    q.add_argument("--start", type=float, default=0)
    q.add_argument("--scale", type=float, default=0.32, help="小窗宽占画布比例")
    q.add_argument("--position", default="右下", choices=list(core.OVERLAY_POSITIONS))
    q.add_argument("--opacity", type=float, default=1.0)
    q.add_argument("--volume", type=float, default=0.0, help="小窗声音音量，0=静音")
    q.add_argument("--border", action="store_true", help="白色描边")
    q.add_argument("--keyframe-preset", default="无", choices=core.KEYFRAME_PRESETS,
                   help="一键关键帧动画")

    q = sub.add_parser("waveform", help="音频波形峰值/波形图")
    q.add_argument("file"); q.add_argument("--buckets", type=int, default=60)
    q.add_argument("--png", help="同时导出波形 PNG 路径")

    sub.add_parser("presets", help="列出导出预设（抖音/B站/小红书…）")
    q = sub.add_parser("subtitle", help="烧录 SRT 字幕"); q.add_argument("file"); q.add_argument("srt"); q.add_argument("out")
    q = sub.add_parser("bgm", help="加背景音乐"); q.add_argument("file"); q.add_argument("music"); q.add_argument("out")
    q.add_argument("--volume", type=float, default=0.5); q.add_argument("--mute-original", action="store_true")
    q = sub.add_parser("extract-audio", help="提取音频"); q.add_argument("file"); q.add_argument("out")
    q = sub.add_parser("cover", help="提取封面帧"); q.add_argument("file"); q.add_argument("out")
    q.add_argument("--at", type=float, default=1.0)
    q.add_argument("--title", default="", help="封面大标题（给了就做封面模板）")
    q.add_argument("--subtitle", default="")
    q.add_argument("--width", type=int, default=1080)
    q.add_argument("--height", type=int, default=1920)
    q = sub.add_parser("gif", help="导出 GIF"); q.add_argument("file"); q.add_argument("out")
    q.add_argument("--start", type=float, default=0); q.add_argument("--duration", type=float, default=3)
    q.add_argument("--width", type=int, default=480)
    q = sub.add_parser("autocut", help="自动剪掉静音段（口播粗剪）"); q.add_argument("file"); q.add_argument("out")
    q.add_argument("--noise", type=float, default=-35.0)
    q = sub.add_parser("render", help="渲染工程 JSON"); q.add_argument("project"); q.add_argument("out")
    q.add_argument("--crf", type=int, default=20); q.add_argument("--bitrate")
    q.add_argument("--width", type=int); q.add_argument("--height", type=int)
    q.add_argument("--preset", choices=list(core.EXPORT_PRESETS),
                   help="平台导出预设（分辨率/码率一键）")

    sub.add_parser("templates", help="列出代码生成视频的内置模板")
    q = sub.add_parser("gen-example", help="导出模板的场景脚本 JSON（改完再渲染）")
    q.add_argument("template"); q.add_argument("out")
    q.add_argument("--param", action="append", help="参数 名称=值，可重复")
    q.add_argument("--params-json", help='参数 JSON，如 {"title":"你好"}')
    q = sub.add_parser("gen-template", help="套内置模板+参数生成视频")
    q.add_argument("template"); q.add_argument("out")
    q.add_argument("--param", action="append", help="参数 名称=值，可重复")
    q.add_argument("--params-json", help='参数 JSON，如 {"title":"你好"}')
    _add_render_opts(q)
    q = sub.add_parser("gen-render", help="按场景脚本 JSON 渲染视频")
    q.add_argument("script"); q.add_argument("out")
    _add_render_opts(q)
    q = sub.add_parser("gen-batch",
                       help="批量生成：模板id或脚本JSON + 参数表(JSON列表/CSV)")
    q.add_argument("template_or_script"); q.add_argument("params_file")
    q.add_argument("--out-dir", required=True)
    _add_render_opts(q)

    q = sub.add_parser("motion", help="动效时间线：presets/sample/export/beats")
    q.add_argument("action", choices=["presets", "sample", "export", "beats"])
    q.add_argument("args", nargs="*")
    q.add_argument("--at", type=float, default=0.4, help="sample 采样时刻（秒）")
    q.add_argument("--duration", type=float, default=0.8)
    q.add_argument("--delay", type=float, default=0.15, help="export 错峰延迟")
    q.add_argument("--title", default="标题"); q.add_argument("--subtitle", default="")
    args = p.parse_args(argv)
    cmd = args.cmd or "gui"
    try:
        if cmd == "version":
            print(f"小狗剪辑 puppy-cut v{__version__}")
        elif cmd == "gui":
            from .gui import run_gui
            run_gui()
        elif cmd == "info":
            _show(core.probe(args.file))
        elif cmd == "trim":
            _show(core.trim_video(args.file, args.out, args.start, args.end, args.lossless))
        elif cmd == "concat":
            _show(core.concat_videos(args.files, args.out, args.transition,
                                     args.duration, args.aspect))
        elif cmd == "speed":
            _show(core.change_speed(args.file, args.out, args.speed))
        elif cmd == "reverse":
            _show(core.reverse_video(args.file, args.out))
        elif cmd == "aspect":
            _show(core.set_aspect_file(args.file, args.out, args.aspect, args.fit))
        elif cmd == "filter":
            _show(core.apply_filter(args.file, args.out, args.name))
        elif cmd == "text":
            _show(core.add_text_file(args.file, args.out, args.text,
                                     args.start, args.duration, args.size,
                                     animation=args.animation))
        elif cmd == "pip":
            _show(core.add_pip_file(args.file, args.overlay, args.out,
                                    start=args.start, scale=args.scale,
                                    position=args.position,
                                    opacity=args.opacity, volume=args.volume,
                                    keyframe_preset=args.keyframe_preset,
                                    border=args.border))
        elif cmd == "waveform":
            peaks = core.waveform_peaks(args.file, args.buckets)
            print(json.dumps({"file": args.file, "buckets": args.buckets,
                              "peaks": peaks}, ensure_ascii=False))
            if args.png:
                print(core.waveform_png(args.file, args.png))
        elif cmd == "presets":
            for key, ep in core.EXPORT_PRESETS.items():
                print(f"{key:12s} {ep['label']}  {ep['fps']}fps  "
                      f"视频{ep['bitrate']}  音频{ep['audio_bitrate']}")
        elif cmd == "subtitle":
            _show(core.burn_subtitles(args.file, args.srt, args.out))
        elif cmd == "bgm":
            _show(core.add_bgm_file(args.file, args.music, args.out,
                                    args.volume, mute_original=args.mute_original))
        elif cmd == "extract-audio":
            _show(core.extract_audio(args.file, args.out))
        elif cmd == "cover":
            if args.title or args.subtitle:
                print(core.make_cover(args.file, args.out, at=args.at,
                                      title=args.title, subtitle=args.subtitle,
                                      width=args.width, height=args.height))
            else:
                print(core.extract_cover(args.file, args.out, args.at))
        elif cmd == "gif":
            print(core.make_gif(args.file, args.out, args.start, args.duration, args.width))
        elif cmd == "autocut":
            _show(core.auto_cut_silence(args.file, args.out, noise_db=args.noise))
        elif cmd == "render":
            proj = core.load_project(args.project)
            _show(core.render_project(proj, args.out, crf=args.crf,
                                      bitrate=args.bitrate, width=args.width,
                                      height=args.height,
                                      export_preset_name=args.preset))
        elif cmd == "templates":
            for t in genvideo.list_templates():
                print(f"{t['id']:18s} {t['label']}（{t['orientation']}）"
                      f" {t['description']}")
                print(f"{'':18s} 参数：{json.dumps(t['params'], ensure_ascii=False)}")
        elif cmd == "gen-example":
            script = genvideo.build_script_from_template(
                args.template, _parse_params(args.param, args.params_json))
            with open(args.out, "w", encoding="utf-8") as f:
                json.dump(script, f, ensure_ascii=False, indent=2)
            print(f"场景脚本已写出：{args.out}（改完用 gen-render 渲染）")
        elif cmd == "gen-template":
            _show(genvideo.render_template(
                args.template, _parse_params(args.param, args.params_json),
                args.out, width=args.width, height=args.height,
                fps=args.fps, crf=args.crf, preset=args.preset))
        elif cmd == "gen-render":
            _show(genvideo.render_script(
                genvideo.load_script(args.script), args.out,
                width=args.width, height=args.height, fps=args.fps,
                crf=args.crf, preset=args.preset))
        elif cmd == "gen-batch":
            rows = genvideo.load_batch_params(args.params_file)
            base_dir = os.path.dirname(os.path.abspath(args.params_file))
            if args.template_or_script.endswith(".json") and \
                    os.path.exists(args.template_or_script):
                with open(args.template_or_script, encoding="utf-8") as f:
                    template_or_script = json.load(f)
                base_dir = os.path.dirname(
                    os.path.abspath(args.template_or_script))
            else:
                template_or_script = args.template_or_script
            results = genvideo.render_batch(
                template_or_script, rows, args.out_dir, base_dir=base_dir,
                width=args.width, height=args.height, fps=args.fps,
                crf=args.crf, preset=args.preset)
            failed = 0
            for r in results:
                if r["ok"]:
                    info = r["info"]
                    print(f"✓ {r['out_path']}（{info['width']}x{info['height']}，"
                          f"{info['duration']:.1f}s）")
                else:
                    failed += 1
                    print(f"✗ 第 {r['index'] + 1} 条失败：{r['error']}",
                          file=sys.stderr)
            print(f"批量完成：{len(results) - failed}/{len(results)} 条成功")
            if failed:
                return 1
        elif cmd == "motion":
            if args.action == "presets":
                for pr in motion.list_presets():
                    print(f"{pr['id']:14s} {pr['label']}")
                print("缓动库：", "、".join(sorted(motion.EASINGS)),
                      "+ cubic-bezier + 物理弹簧")
            elif args.action == "sample":
                tr = motion.build_preset(args.args[0], args.duration)
                print(json.dumps({"preset": args.args[0], "t": args.at,
                                  **{k: round(v, 4) for k, v in
                                     tr.sample(args.at).items()}},
                                 ensure_ascii=False))
            elif args.action == "beats":
                bpm, dur = float(args.args[0]), float(args.args[1])
                print("节拍点（秒）：", motion.beat_times(dur, bpm))
            elif args.action == "export":
                names = [n.strip() for n in args.args[0].split(",") if n.strip()]
                tl = motion.build_stagger_timeline(names, args.duration,
                                                   args.delay)
                out = motion.to_scene_script(tl, title=args.title,
                                             subtitle=args.subtitle)
                with open(args.args[1], "w", encoding="utf-8") as f:
                    json.dump(out, f, ensure_ascii=False, indent=2)
                print(f"已导出动效场景脚本+关键帧参数 -> {args.args[1]}"
                      f"（{len(names)} 轨，总时长 {tl.duration:.2f}s；"
                      f"script 部分可 gen-render）")
    except (core.FFmpegMissing, FileNotFoundError, ValueError, RuntimeError) as e:
        print(f"出错：{e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
