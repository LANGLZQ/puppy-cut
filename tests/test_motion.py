import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cutcore import motion, core, genvideo

class TestEasing(unittest.TestCase):
    def test_easing_endpoints(self):
        for name, fn in motion.EASINGS.items():
            self.assertAlmostEqual(fn(0), 0.0, places=6, msg=name)
            self.assertAlmostEqual(fn(1), 1.0, places=6, msg=name)
    def test_ease_out_faster_than_linear_mid(self):
        self.assertGreater(motion.EASINGS["ease_out_cubic"](0.5), 0.5)
        self.assertLess(motion.EASINGS["ease_in_cubic"](0.5), 0.5)
    def test_back_overshoots(self):
        vals = [motion.EASINGS["ease_out_back"](t / 20) for t in range(21)]
        self.assertGreater(max(vals), 1.0)
    def test_cubic_bezier_css_ease(self):
        ease = motion.cubic_bezier(0.25, 0.1, 0.25, 1.0)
        self.assertAlmostEqual(ease(0), 0.0)
        self.assertAlmostEqual(ease(1), 1.0)
        self.assertGreater(ease(0.5), 0.5)  # CSS ease 中点已过半
        with self.assertRaises(ValueError):
            motion.cubic_bezier(1.5, 0, 0, 1)
    def test_spring_overshoot_and_settle(self):
        vals = [motion.spring_value(t / 30, 170, 12, 1) for t in range(31)]
        self.assertGreater(max(vals), 1.0)          # 低阻尼过冲
        self.assertAlmostEqual(motion.spring_value(3, 100, 20, 1), 1.0, places=2)
        self.assertGreater(motion.spring_settle_time(100, 20, 1), 0)
    def test_unknown_easing_raises(self):
        with self.assertRaises(ValueError):
            motion.get_easing("wobble-wobble")

class TestInterpolateTrack(unittest.TestCase):
    def test_interpolate_multi_keyframe(self):
        self.assertEqual(motion.interpolate(10, [0, 20], [0, 1]), 0.5)
        self.assertEqual(motion.interpolate(30, [0, 20, 40], [0, 1, 0]), 0.5)
        self.assertEqual(motion.interpolate(-5, [0, 20], [0, 1]), 0.0)
        self.assertEqual(motion.interpolate(99, [0, 20], [0, 1]), 1.0)
        self.assertEqual(motion.interpolate(30, [0, 20], [0, 1],
                                            extrapolate="extend"), 1.5)
    def test_interpolate_per_segment_easing(self):
        v = motion.interpolate(0.25, [0, 0.5, 1], [0, 100, 200],
                               easing=["ease_out_cubic", "linear"])
        self.assertGreater(v, 50)
        with self.assertRaises(ValueError):
            motion.interpolate(0, [0, 0], [1, 2])
    def test_track_sample_interpolates_props(self):
        tr = motion.Track("t", [(0, {"x": 0.0, "opacity": 0.0}, "linear"),
                                (1, {"x": 1.0, "opacity": 1.0})])
        mid = tr.sample(0.5)
        self.assertAlmostEqual(mid["x"], 0.5)
        self.assertAlmostEqual(mid["opacity"], 0.5)
        self.assertEqual(tr.sample(-1)["x"], 0.0)
        self.assertEqual(tr.sample(99)["x"], 1.0)
    def test_track_offset_and_validation(self):
        tr = motion.build_preset("fade-up", 0.8)
        tr.offset = 1.0
        self.assertEqual(tr.sample(0.5)["opacity"], 0.0)
        self.assertAlmostEqual(tr.sample(1.8)["opacity"], 1.0)
        with self.assertRaises(ValueError):
            motion.Track("x", [(0, {"color": 1})])
    def test_timeline_stagger_and_frames(self):
        tl = motion.build_stagger_timeline(["fade-up", "pop-spring", "zoom-in"],
                                           duration=0.6, delay=0.15, fps=30)
        self.assertAlmostEqual(tl.duration, 0.9)
        frames = tl.sample_frames()
        self.assertEqual(frames[0]["frame"], 0)
        self.assertGreater(len(frames), 20)
        # 第一轨先动，第三轨在 0.1s 时还没开始
        early = tl.sample(0.1)
        names = list(early)
        self.assertGreater(early[names[0]]["opacity"], 0)
        self.assertEqual(early[names[2]]["opacity"], 0.0)
    def test_presets_all_build_and_sample(self):
        for p in motion.list_presets():
            tr = motion.build_preset(p["id"], 0.8)
            end = tr.sample(0.8)
            self.assertGreaterEqual(end["opacity"], 0.99, p["id"]) \
                if p["id"] != "fade-in-out" else None
        with self.assertRaises(ValueError):
            motion.build_preset("不存在的预设")

class TestExport(unittest.TestCase):
    def test_to_pip_keyframes_simple_and_spring_baked(self):
        simple = motion.to_pip_keyframes(motion.build_preset("fade-up", 0.8))
        self.assertEqual(len(simple), 2)
        self.assertIn(simple[0]["easing"], core.KEYFRAME_EASINGS)
        baked = motion.to_pip_keyframes(motion.build_preset("pop-spring", 0.8))
        self.assertGreater(len(baked), 8)
        self.assertGreater(max(k["scale"] for k in baked), 1.0)  # 弹簧过冲保留
    def test_apply_to_clip_uses_core_pipeline(self):
        clip = {"in": 0.0, "out": 3.0, "x": 0.5, "y": 0.5, "scale": 0.32,
                "opacity": 1.0, "keyframes": []}
        motion.apply_to_clip(clip, motion.build_preset("slide-left", 0.6))
        self.assertTrue(clip["keyframes"])
        expr = core.keyframe_expr(clip, "x", 0.0)
        self.assertTrue(expr)
    def test_to_scene_script_validates(self):
        tl = motion.build_stagger_timeline(["fade-up", "pop-spring"],
                                           duration=0.8, delay=0.2)
        out = motion.to_scene_script(tl, title="新品上市", subtitle="限时优惠")
        script = genvideo.validate_script(out["script"])
        self.assertEqual(len(script["scenes"]), 2)
        self.assertEqual(len(out["motion"]["tracks"]), 2)
    def test_ffmpeg_expr(self):
        expr = motion.ffmpeg_expr(motion.build_preset("fade-up", 0.8), "opacity")
        self.assertIn("if(lt(t,", expr)
        with self.assertRaises(ValueError):
            motion.ffmpeg_expr(motion.build_preset("fade-up"), "color")
    def test_beat_grid(self):
        self.assertEqual(motion.beat_times(2.0, 120), [0.0, 0.5, 1.0, 1.5, 2.0])
        self.assertEqual(motion.snap_to_beat(0.62, 120), 0.5)
        self.assertEqual(motion.snap_to_beat(0.8, 120), 1.0)
    def test_track_dict_roundtrip(self):
        tr = motion.build_preset("pop-spring", 0.8)
        tr2 = motion.Track.from_dict(tr.to_dict())
        self.assertAlmostEqual(tr.sample(0.4)["scale"],
                               tr2.sample(0.4)["scale"], places=6)

class TestCliMotion(unittest.TestCase):
    def test_cli_motion_commands(self):
        from cutcore.cli import main
        self.assertEqual(main(["motion", "presets"]), 0)
        self.assertEqual(main(["motion", "sample", "pop-spring", "--at", "0.4"]), 0)
        self.assertEqual(main(["motion", "beats", "120", "2"]), 0)
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "motion.json")
            self.assertEqual(main(["motion", "export", "fade-up,pop-spring",
                                   out, "--title", "新品上市"]), 0)
            self.assertTrue(os.path.getsize(out) > 100)

if __name__ == "__main__":
    unittest.main()
