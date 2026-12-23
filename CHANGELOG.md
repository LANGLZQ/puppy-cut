# 更新日志

## v1.3.0（2026-12-23）
广搜 cinetic（代码驱动动效/发布片）+ Remotion interpolate/spring
（见 RESEARCH.md 本轮追加），新模块 cutcore/motion.py：
- 缓动库：20 种命名缓动 + cubic-bezier 牛顿求解 + 物理弹簧积分
  （过冲/落定时间），多关键帧分段缓动 interpolate（clamp/extend）
- 关键帧轨道/多轨时间线：x/y/scale/opacity/rotation 真插值采样、
  错峰 stagger、逐帧采样、10 个入场/转场预设、节拍网格 snap
- 导出到现有管线：画中画关键帧（弹簧/贝塞尔采样烘焙）、genvideo
  场景脚本+动效参数 sidecar、ffmpeg 分段表达式
- CLI motion presets/sample/export/beats；GUI「动效脚本」按钮
- 新增测试 19 项（缓动端点/过冲/贝塞尔/弹簧/插值/轨道/错峰/导出/节拍/CLI）

## v1.2.0（2026-12-22）
第三轮宽搜代码生成视频：Remotion（重点）、Revideo、Motion Canvas、
editly、LeClap、Manim（见 RESEARCH.md），学优点真落地（不学云渲染/
付费许可/会员）：

- 场景脚本 JSON（`cutcore/genvideo.py`，自写）：多场景序列，每场景
  时长/背景/标题/字幕/图片/图表数据，样式参数化（颜色/字号/位置
  center-top-bottom 或 x/y 比例/强调色），动画 fade/slide_up/pop/none；
  校验友好报错（指出第几个场景哪个字段、拼写错字段直接点名）
- 模板场景：标题/字幕/图片（fill 裁剪填满或 fit 完整显示）/图表动画
  （柱状图逐帧长高 ease-out，数值标签跟柱顶走，逐柱颜色/单位）
- 内置模板库 7 个：竖屏大标题、横屏片头、横/竖屏数据柱状图、竖屏
  图文卡、竖屏金句、片头+图表+片尾；可列出/套用/导出脚本再改
- 参数化批量生成：同模板或带 {{占位符}} 的脚本 + 参数表
  （JSON 列表/{"items":[...]} / CSV），输出名可指定、重名自动改名，
  单条失败不拖垮整批、结果如实汇总
- ffmpeg 真渲染：竖屏 1080x1920 / 横屏 1920x1080，分辨率可配等比
  缩小（字号随短边等比缩放）；可选背景音乐混音淡出
- CLI：`templates` / `gen-template` / `gen-example` / `gen-render` /
  `gen-batch`；GUI 顶栏第二行：模板选择+标题+尺寸+套模板渲染/
  选脚本渲染/批量生成
- 示例：examples/genvideo-demo.json、genvideo-batch.csv/.json
- 测试新增 14 项（脚本校验/模板参数化/批量任务/渲染命令构建/真渲染
  竖横屏/图表长高像素级验证/图片场景/批量/CLI/GUI 入口），全套 35 项

## v1.1.0（2026-12-22）
第二轮宽搜剪映/CapCut/必剪/快影、Premiere/DaVinci、Kdenlive/Shotcut/OpenShot、
LosslessCut 及 GitHub 的 ffmpeg-workbench/Vidzaro/BetterCut/vidpy（见 RESEARCH.md），
学优点真落地（不学会员/广告/水印）：

- 画中画轨：视频/图片小窗叠加，6 种位置预设、缩放、描边、不透明度、小窗声音混音
- 关键帧引擎：位置/缩放/不透明度随时间动画，5 种缓动（linear/ease_in/ease_out/
  ease_in_out/smooth），编译为 ffmpeg 表达式逐帧渲染；一键预设 5 种
  （淡入淡出/滑入/放大入场/横向漂移/呼吸缩放），预设生成的就是普通关键帧
- 文字动画：fade/slide_up/slide_down/pop
- 导出预设 7 档：抖音/视频号/B站1080P/B站2K超采样/小红书/YouTube/方形
  （分辨率+码率+maxrate+音频+bt709），GUI 顶栏可选，CLI `presets`/`render --preset`
- 音频波形：峰值计算、GUI 音乐轨画波形（后台线程+缓存）、波形 PNG 导出
- 封面模板：抽帧裁切任意尺寸 + 大标题/副标题底框
- GUI：画中画轨行、＋画中画按钮、位置/关键帧/文字动画选择、导出预设选择、
  窗口/时间线尺寸修复（状态栏不再被挤出）；波形线程不再碰 tk（自检发现并修复）
- v1.0 工程打开自动补画中画轨；ffmpeg 缺失仍诚实报错引导安装
- 测试 21 项全过（含画中画漂移/半透明像素级验证、预设尺寸、波形、封面）

## v1.0.0（2026-12-22）
首版。先宽搜剪映/CapCut/必剪/快影、DaVinci/Premiere、Kdenlive/Shotcut/OpenShot、
LosslessCut、Auto-Editor 等国内外与 GitHub 热门剪辑软件，学优点落地（见 RESEARCH.md）。

- 多轨时间线（视频/音乐/文字/字幕）、导入/分割/裁剪/删除/拼接
- 变速、倒放、静音、19 种转场（xfade）、8 种滤镜调色
- 画幅 16:9/9:16/1:1/4:3/3:4/21:9（黑边/裁剪填满）
- 字幕轨 + SRT 导入导出烧录、文字贴纸叠加
- 背景音乐混音/淡入淡出、提取音频、封面帧、GIF 导出
- MP4 导出（CRF/码率）、工程 JSON 保存打开、撤销重做
- 无损流拷贝裁剪（学 LosslessCut）、自动剪静音（学 Auto-Editor）
- GUI 深色时间线 + 抽帧预览；CLI 全套命令；无广告无会员无水印
- 渲染借系统 ffmpeg，没有时诚实报错引导安装
