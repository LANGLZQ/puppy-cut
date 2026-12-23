import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cutcore import core, genvideo  # noqa: E402
from cutcore.cli import main as cli_main  # noqa: E402

HAS_FFMPEG = bool(core.find_ffmpeg())
FAST = dict(fps=15, preset="ultrafast")


def pixel(path, t, x, y, width):
    out = subprocess.check_output(
        [core.find_ffmpeg(), "-v", "error", "-ss", str(t), "-i", path,
         "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    i = (y * width + x) * 3
    return tuple(out[i:i + 3])


class TestScriptValidation(unittest.TestCase):
    def test_valid_multi_scene_defaults(self):
        script = genvideo.validate_script({
            "width": 1080, "height": 1920,
            "scenes": [
                {"type": "title", "title": "标题", "duration": 2},
                {"type": "图表", "duration": 3,
                 "chart": {"labels": "甲|乙", "values": "3|9"}},
                {"type": "subtitle", "text": "字幕一句"},
            ]})
        self.assertEqual([s["type"] for s in script["scenes"]],
                         ["title", "chart", "subtitle"])
        self.assertAlmostEqual(script["duration"], 8.0)
        self.assertEqual(script["scenes"][1]["chart"]["data"][1]["value"], 9.0)
        # 规范化结果可以回喂校验（幂等）
        again = genvideo.validate_script(script)
        self.assertEqual(again["duration"], script["duration"])

    def test_friendly_errors(self):
        bad = [
            ({}, "scenes"),
            ({"scenes": []}, "scenes"),
            ({"width": 1081, "scenes": [{"type": "title", "title": "x"}]},
             "偶数"),
            ({"scenes": [{"type": "title"}]}, "title"),
            ({"scenes": [{"type": "dance", "title": "x"}]}, "type"),
            ({"scenes": [{"type": "title", "title": "x", "duraton": 2}]},
             "不认识的字段"),
            ({"scenes": [{"type": "title", "title": "x",
                          "background": "not-a-color"}]}, "颜色"),
            ({"scenes": [{"type": "chart",
                          "chart": {"labels": "甲|乙", "values": "1"}}]},
             "等长"),
            ({"scenes": [{"type": "chart", "chart": {"data": [0, 0]}}]},
             "全是 0"),
            ({"scenes": [{"type": "image"}]}, "image"),
            ({"scenes": [{"type": "title", "title": "x", "duration": 0}]},
             "duration"),
            ({"scenes": [{"type": "title", "title": "x",
                          "style": {"position": "middle"}}]}, "position"),
        ]
        for script, needle in bad:
            with self.assertRaises(genvideo.ScriptError, msg=str(script)) as cm:
                genvideo.validate_script(script)
            self.assertIn(needle, str(cm.exception))

    def test_missing_image_file_reported(self):
        with self.assertRaises(genvideo.ScriptError):
            genvideo.validate_script(
                {"scenes": [{"type": "image", "image": "/no/such.png"}]},
                check_files=True)

    def test_color_and_wrap(self):
        self.assertEqual(genvideo.normalize_color("#FFB020"), "#ffb020")
        self.assertEqual(genvideo.normalize_color("white"), "#ffffff")
        with self.assertRaises(genvideo.ScriptError):
            genvideo.normalize_color("#12345")
        wrapped = genvideo.wrap_text("这是一句很长很长的中文标题文字啊", 50, 200)
        self.assertIn("\n", wrapped)
        self.assertEqual(genvideo.wrap_text("短", 50, 500), "短")


class TestTemplatesAndBatch(unittest.TestCase):
    def test_template_library(self):
        templates = genvideo.list_templates()
        ids = [t["id"] for t in templates]
        for expected in ("vertical-title", "horizontal-title", "data-chart",
                         "vertical-chart", "product-card", "quote",
                         "intro-chart-outro"):
            self.assertIn(expected, ids)
        for t in templates:
            script = genvideo.build_script_from_template(t["id"], {})
            self.assertGreater(script["duration"], 0, t["id"])
        # 中文标签也能套
        script = genvideo.build_script_from_template("竖屏大标题",
                                                     {"title": "你好"})
        self.assertEqual((script["width"], script["height"]), (1080, 1920))
        self.assertEqual(script["scenes"][0]["title"], "你好")

    def test_template_params_coercion_and_errors(self):
        script = genvideo.build_script_from_template(
            "data-chart", {"duration": "5", "values": "1|2|3",
                           "labels": "a|b|c", "accent": "#00ff88"})
        self.assertEqual(script["scenes"][0]["duration"], 5.0)
        self.assertEqual(script["scenes"][0]["style"]["accent"], "#00ff88")
        with self.assertRaises(genvideo.ScriptError):
            genvideo.build_script_from_template("no-such", {})
        with self.assertRaises(genvideo.ScriptError):
            genvideo.build_script_from_template("vertical-title",
                                                {"titel": "拼写错"})

    def test_apply_params_placeholders(self):
        script = {"width": 1080, "height": 1920, "scenes": [
            {"type": "title", "title": "{{title}}",
             "subtitle": "第{{n}}期", "duration": "{{dur}}"}]}
        out = genvideo.apply_params(script,
                                    {"title": "你好", "n": 3, "dur": 2.5})
        self.assertEqual(out["scenes"][0]["duration"], 2.5)  # 整串保留类型
        self.assertEqual(out["scenes"][0]["subtitle"], "第3期")
        with self.assertRaises(genvideo.ScriptError):
            genvideo.apply_params(script, {"title": "x"})

    def test_batch_jobs_json_csv_and_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "params.csv")
            with open(csv_path, "w", encoding="utf-8") as f:
                f.write("title,subtitle,output\n第一条,副一,one\n"
                        "第一条,副二,one\n")
            rows = genvideo.load_batch_params(csv_path)
            self.assertEqual(len(rows), 2)
            jobs = genvideo.build_batch_jobs("vertical-title", rows, tmp)
            names = [os.path.basename(j["out_path"]) for j in jobs]
            self.assertEqual(names, ["one.mp4", "one_2.mp4"])  # 重名自动改
            json_path = os.path.join(tmp, "params.json")
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump({"items": [{"title": "甲"}, {"title": "乙"}]}, f)
            rows = genvideo.load_batch_params(json_path)
            jobs = genvideo.build_batch_jobs("vertical-title", rows, tmp)
            self.assertEqual(len(jobs), 2)
            self.assertTrue(jobs[0]["out_path"].endswith("甲.mp4"))

    def test_render_command_building(self):
        script = genvideo.build_script_from_template("intro-chart-outro", {})
        args, side = genvideo.build_render_args(
            script, "/tmp/out.mp4", width=270, height=480, fps=15)
        graph = args[args.index("-filter_complex") + 1]
        self.assertIn("concat=n=3", graph)          # 三场景序列
        self.assertIn("eval=frame", graph)          # 柱子逐帧长高
        self.assertIn("drawtext=textfile=", graph)  # 文字走 textfile 免转义
        self.assertIn("color=c=0x14141c:s=270x480", graph)
        self.assertTrue(side)  # 附带文本文件
        with self.assertRaises(genvideo.ScriptError):
            genvideo.build_render_args(script, "/tmp/o.mp4", width=271)


@unittest.skipUnless(HAS_FFMPEG, "需要 ffmpeg")
class TestGenRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="puppy-cut-gen-")
        cls.pic = os.path.join(cls.tmp, "pic.png")
        subprocess.run([core.find_ffmpeg(), "-v", "error", "-y", "-f", "lavfi",
                        "-i", "color=c=teal:s=400x300:d=0.1",
                        "-frames:v", "1", cls.pic], check=True)

    def out(self, name):
        return os.path.join(self.tmp, name)

    def test_vertical_and_horizontal_render(self):
        info = genvideo.render_template(
            "vertical-title", {"title": "竖屏标题", "duration": 1.5},
            self.out("v.mp4"), width=270, height=480, **FAST)
        self.assertEqual((info["width"], info["height"]), (270, 480))
        self.assertAlmostEqual(info["duration"], 1.5, delta=0.25)
        self.assertGreater(os.path.getsize(info["path"]), 5000)
        with open(info["path"], "rb") as f:
            self.assertIn(b"ftyp", f.read(16))  # 真 MP4 文件头
        info = genvideo.render_template(
            "horizontal-title", {"title": "横屏标题", "duration": 1.5},
            self.out("h.mp4"), width=480, height=270, **FAST)
        self.assertEqual((info["width"], info["height"]), (480, 270))

    def test_chart_bars_grow_pixels(self):
        info = genvideo.render_template(
            "data-chart",
            {"title": "销量", "labels": "甲|乙|丙", "values": "3|9|5",
             "duration": 3},
            self.out("chart.mp4"), width=480, height=270, **FAST)
        # 乙柱中心 x≈240，柱顶附近 y=100：早期是背景，晚期是橙色柱体
        early = pixel(info["path"], 0.2, 240, 100, 480)
        late = pixel(info["path"], 2.6, 240, 100, 480)
        self.assertLess(early[0], 80, early)
        self.assertGreater(late[0], 180, late)
        self.assertGreater(late[1], 100, late)

    def test_image_scene_and_script_file(self):
        script = {"width": 1080, "height": 1920, "scenes": [
            {"type": "image", "image": "pic.png", "caption": "图文卡",
             "duration": 1.2},
            {"type": "subtitle", "text": "结束语", "duration": 1.0}]}
        script_path = self.out("script.json")
        with open(script_path, "w", encoding="utf-8") as f:
            json.dump(script, f, ensure_ascii=False)
        loaded = genvideo.load_script(script_path)  # 相对路径按脚本目录解析
        info = genvideo.render_script(loaded, self.out("img.mp4"),
                                      width=270, height=480, **FAST)
        self.assertEqual(info["scenes"], 2)
        self.assertAlmostEqual(info["duration"], 2.2, delta=0.3)
        r, g, b = pixel(info["path"], 0.6, 135, 100, 270)
        self.assertGreater(g, 90)  # teal 图片铺满
        self.assertLess(r, 60)

    def test_batch_render_and_cli(self):
        rows = [{"title": "批量一", "duration": "1.2", "output": "b1"},
                {"title": "批量二", "duration": "1.2", "output": "b2"}]
        results = genvideo.render_batch("vertical-title", rows,
                                        self.out("batch"),
                                        width=270, height=480, **FAST)
        self.assertEqual([r["ok"] for r in results], [True, True])
        for r in results:
            self.assertGreater(os.path.getsize(r["out_path"]), 3000)
        self.assertEqual(cli_main(["templates"]), 0)
        self.assertEqual(cli_main(
            ["gen-template", "quote", self.out("cli.mp4"),
             "--param", "text=命令行金句", "--param", "duration=1.2",
             "--width", "270", "--height", "480", "--fps", "15",
             "--preset", "ultrafast"]), 0)
        self.assertTrue(os.path.exists(self.out("cli.mp4")))
        self.assertEqual(cli_main(["gen-template", "不存在的模板", "x.mp4"]), 1)

    def test_gui_entrypoints_exist(self):
        from cutcore import gui
        for name in ("gen_from_template", "gen_from_script", "gen_batch"):
            self.assertTrue(callable(getattr(gui.PuppyCutApp, name)), name)


if __name__ == "__main__":
    unittest.main()
