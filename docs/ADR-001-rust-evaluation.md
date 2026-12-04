# ADR-001：暂不将 RenPySlim 核心迁移至 Rust（保持纯 Python + 针对性优化）

- **状态**：已拍板（Accepted）
- **日期**：2026-12-04
- **决策范围**：`rtools/` 核心引擎、打包分发形态（`RenPySlim.spec`）、跨平台 CI

## 背景与实证
1. 端到端耗时 85%–95% 在外部进程与 C 库（FFmpeg、Pillow/libwebp、7z、apksigner），重写编排层为 Rust 端到端净收益 < 5%。
2. 现有慢路径（串行 `ffprobe`、`RefIndex` 重复编译正则、已压缩媒体 `ZIP_DEFLATED(9)`、RPA 整文件读入内存）属算法与并发债，纯 Python 即可获得 3x–100x 提速。
3. 核心功能重度依赖 Python 生态（`vendor/unrpyc`、RPA `pickle` 协议 2、`fontTools` CJK 子集化），全量重写会导致功能退化或被迫双语言维护。

## 决策
保持纯 Python 架构，优先清偿 5 项纯 Python 性能债；仅在纯 Python 优化后，面对 >100MB 剧本 / >20,000 资产仍 >15s 或 >4GB 封包受 CPU 限制时，再评估局部 PyO3 扩展（且保留纯 Python fallback）。
