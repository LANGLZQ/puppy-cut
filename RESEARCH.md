# 调研记录：学了谁的优点（2026-12-22）

## 搜索来源
- 国内横评：CSDN《免费手机剪辑App实测盘点：剪映、快影、必剪等6款》、聚焦生活网手机剪辑对比、youres AI 视频剪辑工具横评。
- 国外横评：pocketsquare / filmmakingcentral / mintflow / nsmgraphic / DirJournal / softreco 的 2026 免费剪辑软件对比（DaVinci Resolve、Shotcut、Kdenlive、OpenShot、Premiere 对照）。
- GitHub 生态榜单：opensourcedrop 媒体处理 46 项目、git-homed 开源 CapCut 替代 9 款、open-source-tools 30 款、allreposhere 20 款——LosslessCut（约 47k★）、Shotcut（约 16k★）、Kdenlive（约 6k★）、OpenShot、Auto-Editor（约 6.5k★）、OpenCut、MoviePy、FFmpeg（约 70k★）。

## 学到的优点 → 落地
| 来源 | 优点 | 小狗剪辑落地 |
|---|---|---|
| 剪映/CapCut | 多轨时间线、分割、变速、转场、文字/字幕、画幅比例、背景音乐、无水印导出 | 全部 v1 落地（不学会员素材/广告） |
| 必剪/快影 | 免费素材思路、一键成片/卡点 | 自动剪静音（粗剪一键化）；模板库进路线图 |
| DaVinci/Premiere | 专业时间线、调色、工程文件 | 滤镜调色预设+手动亮度对比饱和；JSON 工程 |
| Kdenlive/Shotcut | 开源无水印、多轨、关键帧、代理 | 无水印无账号；关键帧/代理进路线图 |
| OpenShot | 上手简单、拖拽时间线 | GUI 点击时间线定位/选片段、按钮直达常用操作 |
| LosslessCut | 流拷贝无损裁剪、秒切大文件 | `trim --lossless` |
| Auto-Editor | 自动剪掉静音/停顿 | `autocut` 静音检测粗剪 |
| FFmpeg | xfade 转场、drawtext、subtitles、amix | 渲染引擎全借 ffmpeg，本地离线 |

## 不学的
广告、会员锁功能/素材、水印、强制登录、云端上传素材。

## v1.1.0 加强调研（2026-12-22 第二轮，网络+GitHub）
搜索来源（本轮实际检索）：
- 剪映/CapCut 关键帧/画中画/曲线：抖音剪辑教程合集 https://www.douyin.com/shipin/7321018906179602472 ；AI星图 CapCut 方案 https://www.aistarmap.com/productivity/capcut-app
- 平台导出规格：wavovo《剪映导出…B站与抖音码率阈值与 H.265 参数》（2026-12-14 核对）https://wavovo.com/guides/25766-jianying-export-settings-bilibili-douyin-sharpness-r22 ；川博客 AI 剪辑指南（必剪 B 站生态/快影手感、抖音1080x1920/B站1920x1080/小红书3:4、封面输出）https://www.comedian.cc/?id=1264
- Premiere 27.0 发布说明（Auto Ducking 自动关键帧、实时波形、变速保音调）https://helpx.adobe.com/premiere/desktop/whats-new/release-notes.html ；DaVinci/Premiere 对比（ducking、响度、光流变速）https://songcreator.pro/blog/how-to-add-ai-music-to-video
- Kdenlive What's New（Time Remapping 关键帧缓动曲线、波形、自动 ducking）https://docs.kdenlive.org/en/more_information/whats_new.html ；Shotcut News（Audio Mixing Assistant/自动 ducking、导出预设、波形）https://www.shotcut.org/blog/ ；OpenShot 4.3（自动关键帧、入场/出场动画预设、工程修复）https://www.blogarama.com/technology-blogs/1434698-tech-blog/83549020-why-openshot-big-leap-for-linux-video-editors ；开源剪辑 2026 横评 https://heynomade.com/blog/open-source-video-editing-2026
- GitHub：LosslessCut（无损裁剪/场景静音检测/帧导出）https://github.com/mifi/lossless-cut ；ffmpeg-workbench（时间线+画中画+叠加层关键帧移动/缩放/淡入）https://github.com/AugustineInteractive/ffmpeg-workbench ；Vidzaro（文字动画 Fade/Slide/Bounce、画中画形状）https://github.com/associatenitin/Vidzaro ；BetterCut（关键帧位置/大小/旋转/不透明度、一键动画预设写成普通关键帧、速度曲线）https://glama.ai/mcp/servers/PriyanshMathur1/bettercut ；vidpy（画中画/动画标题/自动 ducking/社交导出）https://pypi.org/project/vidpy-ray/

| 来源 | 优点 | v1.1.0 落地 |
|---|---|---|
| 剪映/CapCut | 画中画轨、关键帧（位置/缩放/不透明度+缓动曲线）、文字动画 | 画中画轨（视频/图片、位置预设、描边、不透明度、小窗声音）+ 关键帧引擎（5 种缓动）+ 一键预设（淡入淡出/滑入/放大入场/横向漂移/呼吸缩放）+ 文字动画 fade/slide/pop |
| 必剪/快影/剪映导出 | 按平台一键规格、封面标题 | 导出预设 7 档（抖音/视频号1080x1920、B站1080P/2K超采样、小红书1080x1440、YouTube、方形，含码率/音频/bt709）+ 封面模板（裁切+大标题+副标题） |
| Premiere/DaVinci/Kdenlive/Shotcut | 时间线音频波形、自动 ducking | 波形峰值计算+GUI 音乐轨画波形+波形 PNG 导出；ducking 进路线图 |
| OpenShot/BetterCut | 一键动画预设生成普通关键帧、可再改 | 关键帧预设就是普通关键帧数据，工程 JSON 可改 |
| LosslessCut/Auto-Editor | 无损裁剪、静音粗剪（v1 已有） | 保持；帧导出升级为封面模板 |

不学：会员/广告/水印/云端素材库/强制登录（同 v1）。
未落地（诚实）：变速曲线、自动 ducking、蒙版/抠像、AI 字幕、实时预览播放、关键帧曲线图编辑器（目前预设+JSON/代码打帧，GUI 无拖拽打帧）。

## v1.2.0 加强调研：代码生成视频（2026-12-22 第三轮，网络+GitHub）
搜索来源（本轮实际检索）：
- Remotion 官方数据集批量渲染 https://www.remotion.dev/docs/dataset-render ；Remotion 技能说明（Composition/Sequence/interpolate/spring、props 必须可序列化、calculateMetadata 按数据定时长）https://github.com/abhayla/algochanakya/blob/HEAD/.claude/skills/remotion-video/SKILL.md ；CSV 批量渲染（bundle 一次、每行 inputProps）https://www.rendercomp.com/blog/batch-render-video-from-csv/ ；中文实测（容器/场景/元素三层、动画从帧号算不用 CSS 过渡、授权分档）https://mywwx.com/articles/206.html
- Revideo（Motion Canvas 的 fork：模板+动态输入 API、无头 renderVideo、MIT）https://awesome.ecosyste.ms/projects/github.com%2Fredotvideo%2Frevideo ；Revideo vs Remotion 对比（生成器场景 vs React 组件、许可证差异）https://www.fluos.io/blog/revideo-vs-remotion
- editly（声明式 JSON 编辑规格、图层类型 title/subtitle/image/fill-color、MIT）https://github.com/mifi/editly ；LeClap（JSON 模板编译到 FFmpeg、schema 校验、一个模板多条视频）https://github.com/heristop/leclap
- Manim（Scene 结构、BarChart 数据动画）https://github.com/ever-just/agentskills/blob/HEAD/skills/manim/SKILL.md

| 来源 | 优点 | v1.2.0 落地 |
|---|---|---|
| Remotion | Composition 声明宽高/fps/时长、Sequence 场景序列、props 参数化、数据集/CSV 批量渲染、动画是帧号的纯函数 | 场景脚本 JSON（width/height/fps+scenes 序列）；模板参数=props；JSON/CSV 参数表批量出片；标题/柱高动画写成时间表达式（确定性、可复现） |
| Revideo/Motion Canvas | 场景按顺序描述、无头渲染函数、模板+动态输入 | scenes 有序列表逐个渲染再 concat；render_script/render_template/render_batch 无头 API，CLI/GUI 共用 |
| editly/LeClap | 声明式 JSON 规格编译到 ffmpeg、schema 校验先于渲染、图层/场景类型化 | 脚本字段白名单校验+友好报错（点名场景与字段）；4 种场景类型 title/subtitle/image/chart；全部编译为一条 ffmpeg filter_complex，不引入浏览器运行时 |
| Manim | 数据图表动画、柱子生长 | 柱状图逐帧长高（scale eval=frame+ease-out 表达式）、数值标签跟柱顶、逐柱颜色/单位 |

不学：Remotion 云渲染 Lambda 与分档付费许可、强制 Node/React 运行时、
会员模板库/水印/广告。实现全部自写，只学概念不抄代码（各项目许可证
MIT/Remotion 自有许可均未引入其代码）。
未落地（诚实）：任意版式编程（只有 4 种内置场景，无自定义组件/CSS）、
折线/饼图等更多图表、场景间转场、spring 弹性动画、实时预览播放器
（Remotion Studio/Player 那种）、并行批量渲染（目前串行）、文字折行
是估算字宽而非真实排版测量。

---
# v1.3.0 调研（2026-12-23，browser.search 实查，只学思路不抄代码）
搜了：cinetic（Leonxlnx/cinetic，MIT，v3：代码驱动发布片/动效设计，
简报→脚本→动画→对音乐切点→检查导出，成品+可改代码、1080p60）、
Remotion interpolate/spring 官方文档（多关键帧分段缓动、clamp 外推、
弹簧 stiffness/damping/mass、动画是帧的纯函数）。
| 对象 | 抽的优点 | 落地 |
|---|---|---|
| cinetic | 动效参数是可改的代码、切点对齐节拍、导出前测量检查 | 动效参数 JSON sidecar 可再改、节拍网格 beat/snap、采样可验证 |
| Remotion interpolate | 多段关键帧+每段独立缓动+外推钳制 | interpolate 分段缓动/clamp/extend |
| Remotion spring | 物理弹簧代替固定曲线，低阻尼过冲 | spring_value 定步长积分+落定时间 |
| Motion Canvas（前轮已查） | 轨道/场景时间线模型 | Track/Timeline 多轨+stagger |
没做及理由：cinetic 的 AI 导演/素材库/Remotion 渲染（需大模型/Node/
浏览器运行时，违纯标准库+ffmpeg 定位）；逐帧像素渲染新引擎（复用现有
ffmpeg 管线导出表达式/关键帧）；音频节拍自动检测（需音频分析，先给
手动 BPM 网格）。代码全自写，未复制 cinetic/Remotion 代码。
