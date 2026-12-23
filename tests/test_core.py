import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cutcore import core  # noqa: E402

HAS_FFMPEG = bool(core.find_ffmpeg())


def make_clip(path, color="red", dur=2.0, tone=440, size="320x240"):
    subprocess.run(
        [core.find_ffmpeg(), "-hide_banner", "-y",
         "-f", "lavfi", "-i", f"color=c={color}:s={size}:r=30:d={dur}",
         "-f", "lavfi", "-i", f"sine=frequency={tone}:duration={dur}",
         "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-c:a", "aac", path],
        check=True, capture_output=True)


class TestPure(unittest.TestCase):
    def test_srt_roundtrip(self):
        subs = [{"start": 0.5, "end": 2.0, "text": "你好世界"},
                {"start": 61.25, "end": 63.0, "text": "第二句"}]
        parsed = core.parse_srt(core.format_srt(subs))
        self.assertEqual(len(parsed), 2)
        self.assertAlmostEqual(parsed[0]["start"], 0.5, places=2)
        self.assertEqual(parsed[1]["text"], "第二句")

    def test_atempo_chain(self):
        self.assertEqual(core.atempo_chain(1.0), "")
        self.assertIn("atempo=2.0", core.atempo_chain(4.0))
        self.assertIn("atempo=0.5", core.atempo_chain(0.25))

    def test_aspects(self):
        proj = core.new_project(aspect="9:16")
        self.assertEqual((proj["width"], proj["height"]), (1080, 1920))
        with self.assertRaises(ValueError):
            core.new_project(aspect="3:2")

    def test_editor_undo_redo(self):
        proj = core.new_project()
        ed = core.Editor(proj)
        ed.checkpoint()
        core.add_subtitle(ed.proj, 0, 1, "hi")
        self.assertEqual(len(ed.proj["subtitles"]), 1)
        self.assertTrue(ed.undo())
        self.assertEqual(len(ed.proj["subtitles"]), 0)
        self.assertTrue(ed.redo())
        self.assertEqual(len(ed.proj["subtitles"]), 1)


@unittest.skipUnless(HAS_FFMPEG, "需要 ffmpeg")
class TestRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="puppy-cut-test-")
        cls.a = os.path.join(cls.tmp, "a.mp4")
        cls.b = os.path.join(cls.tmp, "b.mp4")
        make_clip(cls.a, "red", 2.0, 440)
        make_clip(cls.b, "blue", 2.0, 880)
        cls.music = os.path.join(cls.tmp, "music.wav")
        subprocess.run([core.find_ffmpeg(), "-hide_banner", "-y", "-f", "lavfi",
                        "-i", "sine=frequency=220:duration=5", cls.music],
                       check=True, capture_output=True)

    def out(self, name):
        return os.path.join(self.tmp, name)

    def test_probe(self):
        info = core.probe(self.a)
        self.assertTrue(info["has_video"] and info["has_audio"])
        self.assertAlmostEqual(info["duration"], 2.0, delta=0.2)
        self.assertEqual((info["width"], info["height"]), (320, 240))

    def test_project_render_transition_text_subtitle_bgm(self):
        proj = core.new_project(aspect="16:9")
        proj["width"], proj["height"] = 640, 360
        core.add_video_clip(proj, self.a)
        core.add_video_clip(proj, self.b, transition="fade",
                            transition_duration=0.5, filter_name="鲜艳")
        core.add_text_clip(proj, "小狗剪辑", start=0.2, duration=1.5, size=42)
        core.add_subtitle(proj, 0.2, 1.8, "第一句字幕")
        core.add_subtitle(proj, 2.0, 3.4, "第二句字幕")
        core.add_audio_clip(proj, self.music, volume=0.4, fade_out=0.5)
        self.assertAlmostEqual(core.total_duration(proj), 3.5, delta=0.05)
        info = core.render_project(proj, self.out("full.mp4"))
        self.assertEqual((info["width"], info["height"]), (640, 360))
        self.assertAlmostEqual(info["duration"], 3.5, delta=0.25)
        self.assertTrue(info["has_audio"])

    def test_split_and_delete(self):
        proj = core.new_project()
        clip = core.add_video_clip(proj, self.a)
        left, right = core.split_clip(proj, clip["id"], 1.0)
        self.assertEqual(len(core.main_clips(proj)), 2)
        self.assertAlmostEqual(core.total_duration(proj), 2.0, delta=0.05)
        core.delete_clip(proj, right["id"])
        self.assertAlmostEqual(core.total_duration(proj), 1.0, delta=0.05)

    def test_speed_reverse_aspect(self):
        info = core.change_speed(self.a, self.out("fast.mp4"), 2.0)
        self.assertAlmostEqual(info["duration"], 1.0, delta=0.2)
        info = core.reverse_video(self.a, self.out("rev.mp4"))
        self.assertAlmostEqual(info["duration"], 2.0, delta=0.2)
        info = core.set_aspect_file(self.a, self.out("vert.mp4"), "9:16", "fill")
        self.assertEqual((info["width"], info["height"]), (1080, 1920))

    def test_trim_lossless_and_extract(self):
        info = core.trim_video(self.a, self.out("trim.mp4"), 0.5, 1.5)
        self.assertAlmostEqual(info["duration"], 1.0, delta=0.2)
        info = core.trim_video(self.a, self.out("trim2.mp4"), 0.0, 1.0,
                               lossless=True)
        self.assertTrue(info["has_video"])
        info = core.extract_audio(self.a, self.out("a.mp3"))
        self.assertTrue(info["has_audio"] and not info["has_video"])
        cover = core.extract_cover(self.a, self.out("cover.jpg"), at=0.5)
        self.assertGreater(os.path.getsize(cover), 0)
        gif = core.make_gif(self.a, self.out("a.gif"), duration=1.0, width=160)
        self.assertGreater(os.path.getsize(gif), 0)

    def test_bgm_and_subtitle_file(self):
        info = core.add_bgm_file(self.a, self.music, self.out("bgm.mp4"))
        self.assertTrue(info["has_audio"])
        srt = self.out("subs.srt")
        with open(srt, "w", encoding="utf-8") as f:
            f.write(core.format_srt([{"start": 0.1, "end": 1.5, "text": "烧录字幕"}]))
        info = core.burn_subtitles(self.a, srt, self.out("sub.mp4"))
        self.assertTrue(info["has_video"])

    def test_autocut_silence(self):
        src = self.out("talk.mp4")
        subprocess.run(
            [core.find_ffmpeg(), "-hide_banner", "-y",
             "-f", "lavfi", "-i", "color=c=green:s=320x240:r=30:d=4",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
             "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo:d=2",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
             "-filter_complex", "[1:a][2:a][3:a]concat=n=3:v=0:a=1[a]",
             "-map", "0:v", "-map", "[a]", "-shortest",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", src],
            check=True, capture_output=True)
        silences = core.detect_silence(src)
        self.assertTrue(silences, "应检测到中间静音段")
        info = core.auto_cut_silence(src, self.out("cut.mp4"))
        self.assertLess(info["duration"], 3.2)

    def test_project_save_load(self):
        proj = core.new_project(name="测试工程")
        core.add_video_clip(proj, self.a)
        path = self.out("proj.json")
        core.save_project(proj, path)
        loaded = core.load_project(path)
        self.assertEqual(loaded["name"], "测试工程")
        self.assertEqual(len(core.main_clips(loaded)), 1)


if __name__ == "__main__":
    unittest.main()


def pixel(path, t, x, y, width):
    out = subprocess.check_output(
        [core.find_ffmpeg(), "-v", "error", "-ss", str(t), "-i", path,
         "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    i = (y * width + x) * 3
    return tuple(out[i:i + 3])


class TestPureV11(unittest.TestCase):
    def test_export_presets(self):
        self.assertEqual(core.export_preset("douyin")["width"], 1080)
        self.assertEqual(core.export_preset("抖音竖屏")["height"], 1920)
        self.assertEqual(core.export_preset("xiaohongshu")["height"], 1440)
        with self.assertRaises(ValueError):
            core.export_preset("不存在")

    def test_keyframe_expr_and_validation(self):
        clip = {"in": 0, "out": 2, "x": 0.5, "y": 0.5, "scale": 0.3,
                "opacity": 1.0, "keyframes": []}
        self.assertEqual(core.keyframe_expr(clip, "x", 0), "0.500000")
        core.add_keyframe(clip, 0, x=0.0, easing="ease_out")
        core.add_keyframe(clip, 2, x=1.0)
        expr = core.keyframe_expr(clip, "x", 1.0)  # 片段从时间线 1s 开始
        self.assertIn("if(lt(t,1.000),0.000000", expr)
        self.assertIn("clip((t-1.000)/2.000,0,1)", expr)
        with self.assertRaises(ValueError):
            core.add_keyframe(clip, 99, x=0)
        with self.assertRaises(ValueError):
            core.add_keyframe(clip, 1)  # 没带属性
        with self.assertRaises(ValueError):
            core.add_keyframe(clip, 1, opacity=2)

    def test_keyframe_presets(self):
        for name in core.KEYFRAME_PRESETS[1:]:
            clip = {"in": 0, "out": 3, "x": 0.97, "y": 0.97, "scale": 0.3,
                    "opacity": 0.9, "keyframes": []}
            core.apply_keyframe_preset(clip, name)
            self.assertGreaterEqual(len(clip["keyframes"]), 2, name)
            times = [k["t"] for k in clip["keyframes"]]
            self.assertEqual(times, sorted(times), name)

    def test_old_project_migration(self):
        proj = core.new_project()
        proj["tracks"] = [t for t in proj["tracks"] if t["kind"] != "overlay"]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "old.json")
            core.save_project(proj, path)
            loaded = core.load_project(path)
        self.assertEqual(core.track_of(loaded, "overlay")["clips"], [])


@unittest.skipUnless(HAS_FFMPEG, "需要 ffmpeg")
class TestRenderV11(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="puppy-cut-v11-")
        cls.main = os.path.join(cls.tmp, "main.mp4")
        cls.pip = os.path.join(cls.tmp, "pip.mp4")
        make_clip(cls.main, "blue", 3.0, 440, "640x360")
        make_clip(cls.pip, "red", 3.0, 880, "320x240")
        cls.logo = os.path.join(cls.tmp, "logo.png")
        subprocess.run([core.find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi",
                        "-i", "color=c=yellow:s=200x200:d=0.1",
                        "-frames:v", "1", cls.logo], check=True)

    def out(self, name):
        return os.path.join(self.tmp, name)

    def test_pip_keyframe_drift_pixels(self):
        info = core.add_pip_file(self.main, self.pip, self.out("drift.mp4"),
                                 scale=0.3, keyframe_preset="横向漂移")
        self.assertEqual((info["width"], info["height"]), (640, 360))
        early = pixel(info["path"], 0.2, 100, 280, 640)
        late = pixel(info["path"], 2.8, 540, 280, 640)
        self.assertGreater(early[0], 200)   # 红色小窗在左
        self.assertGreater(late[0], 200)    # 漂移到右
        self.assertGreater(pixel(info["path"], 2.8, 100, 280, 640)[2], 200)

    def test_pip_image_opacity_border_and_fade(self):
        info = core.add_pip_file(self.main, self.logo, self.out("img.mp4"),
                                 position="左上", opacity=0.5, border=True)
        r, g, b = pixel(info["path"], 1.0, 100, 100, 640)
        self.assertTrue(90 < r < 170 and 90 < g < 170, (r, g, b))  # 黄蓝半透明混合
        proj = core.new_project()
        proj["width"], proj["height"] = 640, 360
        core.add_video_clip(proj, self.main)
        clip = core.add_overlay_clip(proj, self.pip, start=0.5, out=2.0,
                                     position="居中", volume=0.5)
        core.apply_keyframe_preset(clip, "淡入淡出")
        info = core.render_project(proj, self.out("fade.mp4"))
        self.assertAlmostEqual(info["duration"], 3.0, delta=0.25)
        self.assertTrue(info["has_audio"])  # 小窗声音混入不报错

    def test_text_animations_render(self):
        for anim in ("fade", "slide_up", "slide_down", "pop"):
            info = core.add_text_file(self.main, self.out(f"t_{anim}.mp4"),
                                      "小狗剪辑", duration=2.0, animation=anim)
            self.assertTrue(info["has_video"], anim)

    def test_waveform_and_cover(self):
        peaks = core.waveform_peaks(self.main, buckets=30)
        self.assertEqual(len(peaks), 30)
        self.assertTrue(all(0 <= p <= 1 for p in peaks))
        self.assertGreater(max(peaks), 0.05)
        png = core.waveform_png(self.main, self.out("wave.png"),
                                width=600, height=120)
        self.assertGreater(os.path.getsize(png), 0)
        cover = core.make_cover(self.main, self.out("cover.jpg"), at=0.5,
                                title="我的封面", subtitle="副标题",
                                width=540, height=960)
        info = core.probe(cover)
        self.assertEqual((info["width"], info["height"]), (540, 960))

    def test_export_preset_render(self):
        proj = core.new_project()
        core.add_video_clip(proj, self.main)
        info = core.render_project(proj, self.out("dy.mp4"),
                                   export_preset_name="douyin")
        self.assertEqual((info["width"], info["height"]), (1080, 1920))
        info = core.render_project(proj, self.out("xhs.mp4"),
                                   export_preset_name="小红书竖屏")
        self.assertEqual((info["width"], info["height"]), (1080, 1440))
