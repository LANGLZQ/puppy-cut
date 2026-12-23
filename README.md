# 小狗剪辑 puppy-cut

无广告、无会员、无水印的视频剪辑软件，类似剪映的常用功能，本地离线渲染。

> **实话**：这不是剪映全功能克隆。剪映有海量模板/素材库、AI 自动字幕、智能抠像等多年积累；小狗剪辑 v1 把最常用的剪辑功能真落地，差距在下方路线图里写清，每日加强逐步补。

## 前置：安装 ffmpeg（免费）
渲染借系统 ffmpeg，没有时软件会明确报错并给出安装方法：
- Windows：`winget install Gyan.FFmpeg`
- macOS：`brew install ffmpeg`
- Linux：`sudo apt install ffmpeg`

## 功能（v1.3.0）
- **多轨时间线**：主视频 / 画中画 / 背景音乐 / 文字 / 字幕五轨，GUI 点击定位、选片段，音乐轨显示音频波形
- **画中画+关键帧**：视频/图片小窗叠加（6 种位置、描边、不透明度、小窗声音混音）；关键帧动画位置/缩放/不透明度，5 种缓动，一键预设：淡入淡出/滑入/放大入场/横向漂移/呼吸缩放
- **文字动画**：fade 淡入淡出 / slide_up / slide_down / pop 弹出
- **导出预设**：抖音/视频号 1080x1920、B站 1080P/2K超采样、小红书 1080x1440、YouTube、方形（分辨率/码率/音频/bt709 一键）
- **封面模板**：抽帧裁切 + 大标题/副标题；**波形**：峰值数据 + 波形 PNG
- **剪辑**：导入、分割、裁剪、删除、拼接、变速（0.25~4x 链式）、倒放、静音/音量
- **转场**：淡入淡出、叠化、擦除、滑动、圆形等 19 种（ffmpeg xfade）
- **滤镜调色**：鲜艳/清新/暖阳/冷调/黑白/复古/夜景 + 亮度对比饱和
- **画幅**：16:9 / 9:16 / 1:1 / 4:3 / 3:4 / 21:9，加黑边或裁剪填满
- **字幕**：手动字幕、SRT 导入导出、烧录进画面（中文正常）
- **文字贴纸**：任意时间段叠加文字（底框可选）
- **音频**：背景音乐混音、音量、淡入淡出、提取音频
- **导出**：MP4（CRF/码率可选）、封面帧、GIF
- **工程**：JSON 保存/打开、撤销/重做
- **学 LosslessCut**：`trim --lossless` 流拷贝无损裁剪（快，切点在关键帧附近）
- **学 Auto-Editor**：`autocut` 自动剪掉静音段（口播粗剪）
- **动效时间线（学 cinetic/Remotion，v1.3 新增）**：缓动库 20 种
  （多项式/正弦/指数/回弹/弹性/弹跳）+ CSS cubic-bezier 求解 + 物理弹簧
  （stiffness/damping/mass，过冲与落定真积分）；多属性关键帧轨道
  （x/y/scale/opacity/rotation 分段缓动真插值）、多轨时间线错峰入场、
  逐帧采样；10 个动效预设（上浮淡入/弹簧弹出/旋转入场/弹跳落入/缓慢推镜…）；
  节拍网格（切点对齐 BPM）；导出到现有管线：画中画关键帧（复杂缓动采样
  烘焙保留过冲）、genvideo 场景脚本+关键帧参数、ffmpeg 表达式。
  CLI `motion presets/sample/export/beats`，GUI「动效脚本」按钮
- **代码生成视频（学 Remotion，v1.2 新增）**：场景脚本 JSON 多场景序列
  （标题/字幕/图片/柱状图数据动画，逐帧长高），参数化模板库 7 个
  （竖屏大标题/横屏片头/横竖屏数据图/图文卡/金句/片头+图表+片尾），
  同模板+参数表（JSON 列表/CSV）批量出片；竖屏 1080x1920、横屏
  1920x1080，分辨率可配等比缩小快速预览；脚本带校验、报错指出第几个
  场景哪个字段。GUI 顶栏第二行有模板/标题/尺寸选择与渲染/批量按钮。
  示例：`examples/genvideo-demo.json`、`examples/genvideo-batch.csv`

## 用法
```bash
python puppy_cut.py                 # 打开 GUI
python puppy_cut.py info 视频.mp4
python puppy_cut.py concat 成片.mp4 a.mp4 b.mp4 --transition dissolve
python puppy_cut.py trim 视频.mp4 片段.mp4 --start 5 --end 15
python puppy_cut.py aspect 视频.mp4 竖版.mp4 9:16 --fit fill
python puppy_cut.py subtitle 视频.mp4 字幕.srt 成片.mp4
python puppy_cut.py bgm 视频.mp4 音乐.mp3 成片.mp4 --volume 0.4
python puppy_cut.py autocut 口播.mp4 粗剪.mp4
python puppy_cut.py render 工程.json 成片.mp4 --crf 18
python puppy_cut.py pip 主片.mp4 小窗.mp4 成片.mp4 --position 右下 --keyframe-preset 横向漂移
python puppy_cut.py text 主片.mp4 成片.mp4 "标题" --animation pop
python puppy_cut.py presets                     # 看平台导出预设
python puppy_cut.py render 工程.json 成片.mp4 --preset douyin
python puppy_cut.py waveform 音乐.mp3 --png 波形.png
python puppy_cut.py cover 主片.mp4 封面.jpg --title "大标题" --subtitle "副标题"
python puppy_cut.py templates                  # 代码生成：列内置模板与参数
python puppy_cut.py gen-template vertical-title 片头.mp4 --param title=新品上市 --param subtitle=限时优惠
python puppy_cut.py gen-template data-chart 数据.mp4 --param title=销量 --param "labels=一月|二月|三月" --param "values=12|19|26"
python puppy_cut.py gen-example intro-chart-outro 我的脚本.json   # 导出脚本改完再渲染
python puppy_cut.py gen-render examples/genvideo-demo.json 演示.mp4
python puppy_cut.py motion presets
python puppy_cut.py motion sample pop-spring --at 0.4
python puppy_cut.py motion export fade-up,pop-spring 动效.json --title 新品上市
python puppy_cut.py motion beats 120 8
python puppy_cut.py gen-render 我的脚本.json 成片.mp4 --width 540 --height 960   # 等比缩小快速预览
python puppy_cut.py gen-batch vertical-title examples/genvideo-batch.csv --out-dir out/
python puppy_cut.py gen-batch 我的脚本.json 参数表.json --out-dir out/   # 脚本里用 {{参数名}} 占位
```

## 已知短板与路线图
- 预览是抽帧静态预览，不是实时播放（v1.1 实时预览/播放）
- 无 AI 自动字幕（v1.2 接本地语音识别）、无智能抠像/蒙版/关键帧动画（v1.3）
- 无素材/音效库（本地素材库待做）；代码生成已有参数化模板库，但不是
  Remotion 那种任意 React/CSS 版式——只有内置 4 种场景（标题/字幕/图片/
  柱状图），无折线/饼图、无场景间转场、无实时预览播放器（渲染后看成片），
  文字折行是估算字宽、长标题可能溢出；画中画 GUI 不能拖拽打关键帧
  （预设+工程 JSON/代码打帧），无关键帧曲线图编辑器
- 无变速曲线、自动 ducking（BGM 避让说话）、蒙版/抠像
- 倒放长片段吃内存；变速不保音调（atempo 保音调但极端倍率音质下降）
- GUI 未真机桌面验证（Xvfb 离屏截图检查过）
- 安卓版在每日加强路线中
