RenPySlim 演进路线图（v0.19 → v1.0）

> **状态（2026-12-05）：本文件是规划稿，不是已完成清单。**
> §2.1 里 RPA 零拷贝去重、APK STORED/DEFLATED 分级已随 2026-12-04 的
> 十个 PR 落地；AST 扫描里的 Live2D/Spine 纹理保护也已接入 project 与
> dist 两条换格式路径（见 rtools/pipeline.py 的 protected_textures）。
> 仍**已实现但尚未接入主流水线**的：图片分辨率降采样、Opus 音频、
> renpyslim.toml 规则、RPA by-type 分包、Remap v2、HTML 报告——
> 它们是带单测的能力函数但无调用点，接线与默认值是独立决策，待排期。
> §4.2 的五层金字塔与 ci-pr / ci-nightly 工作流已建，但 L3 Playwright
> 与 Hypothesis 属性测试尚未落地；pyright 也未纳入 CI。


________________


一、产品演进四大主线
1. 从“全局一刀切压缩器”升级为“声明式规则驱动的发布管线”
2. 突破纯格式转换天花板：向分辨率、Opus 语音分层、零拷贝去重与 AST 引用发现要增量
3. 无 Mac 真机闭环三平台（Win/Linux/macOS）自动化构建、测试与分发
4. 零框架渐进式披露 UI：新手 3 步无脑上手 × 专家精细化全控


________________


二、高 ROI 新功能与压缩/扫描升级蓝图
2.1 核心压缩与扫描替换升级（兼顾 Ren'Py 7 vs 8 版本门控）
优先级
	方案
	预计额外瘦身
	Ren'Py 7/8 兼容
	核心价值与安全护栏
	P0
	Opus 音频 + 语音/SFX/BGM 语义分层
	45%–75%（语音最高 80%+）
	7.4+ / 8.x（fail-closed 版本门控）
	保留循环标签；单声道降混前检测声道相关性防伤 ASMR
	P0
	内容感知图片分流（WebP 无损/有损自适应 + Alpha 剥离）
	20%–55%
	7.x / 8.x 全兼容
	像素图/UI 走无损 WebP，剥离假透明 Alpha，已有 WebP 防代际劣化
	P0
	RPA-3.0 内容寻址零拷贝去重（SHA-256 共享偏移）
	5%–30%
	7.x / 8.x 全兼容
	逐字节无损、不改脚本文件名、零风险
	P0
	APK 分级压缩（媒体 STORED + 脚本/字体 DEFLATED-9）
	3%–12% + 降启动内存
	7.x / 8.x 全兼容
	符合 Android zipalign 最佳实践并修复 remap 增量合并
	P0
	图片分辨率体检与安全降采样（Resolution Cap）
	40%–70%（4K→1080p/720p）
	7.x / 8.x 全兼容
	默认关闭；gui/ 与极端宽高比（>4:1）雪碧图默认豁免
	P1
	词法安全 + AST + pickletools 混合引用扫描引擎
	释放大批量换格式红利
	7.x / 8.x 全兼容
	识别 images/ 自动加载、动态模板与 auto_voice；自动保护 Live2D/Spine 图集
	P1
	运行时重映射 v2（外置规则表 + 链式回调共存）
	降低大工程启动膨胀
	7.4+ / 8.x
	init -999+init 999 链式包装不覆盖游戏回调；支持 list_files 与熔断开关
	P1
	AVIF 图片（8.3+）、oxipng/pngquant+SSIM 熔断、字体 WOFF2（8.5+）
	AVIF 25%–45%；WOFF2 40%–60%
	按 script_version.txt 严格门控
	禁止 FASTOCTREE 静默劣化；WOFF2 校验 30MB 大表上限
	2.2 开发者与分发者高价值工作流功能
1. renpyslim.toml 声明式项目配置与分路径规则（P0）：纯标准库 tomllib，按 glob 目录区分 UI/CG/背景/语音策略与排除白名单，随 Git 入库。
2. RPA by-type 智能分包与发行渠道预设（P0）：拆分 scripts/images/audio/movies/fonts.rpa 解决 Steam/itch 改一句台词重下数 GB 痛点；内置 steam / itch（1GB 预算预警） / mobile 预设。
3. 瘦身前后可视化 HTML 差异审计报告（P1）：面向美术与制作人的单文件 HTML 报告（体积分布、Top 节省项、抽样对比）。
4. 跨平台路径大小写体检（P1）：基于 RefIndex 零成本检出“Windows 正常、Linux/Mac/Android 报找不到文件崩溃”的大小写错配。
5. 批量队列处理 + CI/CD 体积预算闸门（P1）：CLI 新增 batch 与 analyze --max-total-mb / --fail-on-missing-glyphs / --markdown-summary。


________________


三、界面与功能排布改造（零框架渐进式披露）
坚持零前端构建工具、零第三方框架，对 web/static/{index.html, app.js, styles.css, i18n.js} 做三阶段增量改造：


* 导航重组：合并“超级打包器 + 成品瘦身”为 「智能瘦身与打包」工作台（通过轻量 POST /api/probe 自动识别工程/成品/压缩包/APK 并显示可纠偏徽章）；保留 「APK 瘦身」「独立字体瘦身」 专业工具；将 「任务历史」 从设置页升格为一级侧边栏入口。
* 极简模式（默认：3 步无脑上手）：① 统一输入与自动识别 → ② 分类占比条 + 智能建议条 → ③ 3 张带实时预估节省的场景预设卡片 + 显式“优化并打包 / 只优化不打包”切换 + 一键执行。
* 专家模式（顶栏切换 / 高级抽屉）：分 Tab 抽屉（图片 / 音视频 / 字体安全垫 / 规则白名单与并发 / 红框高危区），支持滑块/阈值覆写与 JSON 配置导入导出；结果页改用“瘦身前后对比条 + 只优化完一键继续打包”。


________________


四、无 macOS 真机的 Mac 兼容与三平台 CI/测试金字塔
4.1 无 Mac 真机闭环方案
* 利用 GitHub 公开仓库免费 macos-latest (ARM64) Runner 替代物理机。
* ci-macos.yml：全量 pytest + PATH="/usr/bin:/bin:/usr/sbin:/sbin" 极简环境变量探针（复现 Finder 双击）+ 合成 .app 端到端冒烟（校验外壳/软链/0755/签名警告/ad-hoc 重签）。
* release-macos.yml：按 requirements-lock.txt 冻结、sips+iconutil 生成 .icns、codesign --force --deep --sign - ad-hoc 签名与 --verify --strict、带 -psn_0_12345 拉起 .app 探活 /api/env、hdiutil 出 .dmg 与 ditto 出 .zip，文档顶部提供 xattr -cr /Applications/RenPySlim.app 首次打开指引。
4.2 五层自动化测试金字塔与三层 CI 触发
* L0 静态门禁（<10s）：pip check + ruff（升级至 F,E9,B,UP,S）+ pyright 渐进纳管 + gate 契约守卫（取代硬编码 test_test_count_baseline.py，改用 pytest-cov 下限）。
* L1 极速单测（<15s）：pytest -n auto -m "unit or gate" + 抽取 tests/factories.py 统一合成工程/成品/APK/假 SDK 工厂 + 渐进归并 16 个碎片化批次测试文件。
* L2 真实工具链集成（1–3m）：真实 FFmpeg / py7zr / JDK keytool + apksigner 端到端校验可解码性与单调不增不变量；配合 RENPYSLIM_STRICT_TOOLS=1 防静默跳过。
* L3 前端 E2E（1–2m）：pytest-playwright（Chromium headless）覆盖核心入口、in_place 确认阻断、断线重连、8 语无溢出与暗/亮主题。
* L4 安全与鲁棒性（30–60s）：Hypothesis 属性测试覆盖畸形 RPA/rpyc、Zip-Slip/Tar 软链逃逸、嵌套 {font=} 标签。
* CI 编排现状（2026-12-10 按“少烧服务器”重排）：ci.yml（Windows 3.13，PR + main）｜ci-linux.yml（PR 跑 3.12+3.13，main 只跑 3.13）｜ci-macos.yml（只跑 PR / 手工，10x 计费不逐提交）｜ci-nightly.yml（3.12 × 三平台兜底，也是直推 main 的 macOS 兜底）｜release.yml / release-macos.yml（冻结打包 + SHA256 回验 + 产物冒烟）。原 ci-pr.yml 已删除：它跑的全量 pytest 与主 CI 完全重复，独占的 node --check 已并入各条。