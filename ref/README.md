# 参考项目

本工程的自动化与可行性研究参考了以下两个开源项目。它们的代码仅在本机归档于
`ref/auto-ls/` 与 `ref/dlss5-anywhere/` 供查阅，**不随本仓库分发**，请直接访问原仓库：

| 用途 | 项目 | 本工程对应文档 |
|---|---|---|
| 进程监控 / 按进程配置 / 延迟触发 / 退出还原的自动化骨架 | [Wurielle/auto-lossless-scaling](https://github.com/Wurielle/auto-lossless-scaling)（`dev` 分支） | `README.md` 第八节「整数倍分辨率与全屏缩放」 |
| DLSS 5 神经渲染在任意窗口上的可行性研究 | [Won-Cafe/dlss5-anywhere](https://github.com/Won-Cafe/dlss5-anywhere)（v0.0.7） | `DLSS5_可行性评估.md` |

各项目的许可与版权归其原作者所有。本仓库只实现了与它们思路对齐的自有代码
（`tools/mzscale.py`），未复制其源码。
