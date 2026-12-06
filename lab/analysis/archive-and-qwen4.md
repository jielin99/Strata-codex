# Arc 140T 旧实验归档与 Qwen4 分支的关系

## 已归档的内容

2026-10-14 至 2026-10-20 的实验使用 Windows 11、Arc 140T 和 Qwen3.8-Flash-Next IQ3_XXS，目标是改进单流解码。实验计划、测量工具、筛选后的逐轮数据及收尾结论已归档在 `lab/140t`。原始目录 `strata-lab` 里的可执行文件、中间二进制输出、逐次日志和崩溃转储属于那轮实验的本机材料。需要复查旧测量或崩溃时，可以单独保存这些材料。

- [实验目录与归档规则](../README.md)
- [逐轮结果](../results/)
- [收尾总结和采用过的配置](closing.md)
- [旧 Intel/NPU 功能分支，提交 76b68817](https://github.com/jielin99/Strata-codex/tree/76b68817f0f44894d025b2388fa5df1a3321f883)

## 与当前 Qwen4 的关系

旧功能分支基于上游 `v0.1.43.1`。当前 `local-v0.2.28-arc140t` 从上游 `v0.2.28` 基线 `e654c3151` 开始，核对时分支末端为 `ead652b4c`。旧分支的 24 个原提交都保存在旧分支，当前分支的提交历史另行发展。

| 项目 | 当前 Qwen4 分支的状态 |
| --- | --- |
| Windows Intel SYCL | 使用新版上游的 SYCL 后端，并在本分支接上 Arc 140T 的 oneAPI / Level Zero 预检、共享内存预算、本地 `q4_lite` 构建和启动配置。 |
| 核显同步与稳定性 | 140T 配置启用 `STRATA_WINDOW_SYNC=1` 与 `STRATA_VERIFY_STEPPED=1`，后者用于发布驻留 PLE 的就绪标志。同步开关在当前上游基线中已有实现。 |
| 旧模型的解码实验 | 按开关名核对了当前 SYCL 源码。九个旧实验开关仍在旧分支，包括 `STRATA_MMVQ_Q6_SWAR`、`STRATA_Q2_SWAR`、`STRATA_GU_GRID_SLM2` 和 `STRATA_MMVQ_XSLM`。当前同名 `STRATA_HC_Q8` 读取值 `1`，旧分支测试的值 `2` 是另一条路径。 |
| Intel NPU | 旧分支包含 OpenVINO 设备枚举和数值诊断。当前 Qwen4 主模型通过 Arc 140T 推理，图像编码可交给 CPU。 |
| 日常 Qwen4 运行 | 以当前分支的 `UD-IQ4_XS` 共享内存方案为准。已验收 128K、嵌入式 MTP、XMX 预填充、长前缀复用和 CPU 识图。 |

以后跟进上游或尝试旧开关时，以当前 Qwen4 的权重、上下文和输入重做端到端对照。旧调研结果适合用来筛选候选方向。 [当前 Qwen4 的构建与验收手册](https://github.com/jielin99/Strata-codex/blob/ead652b4ced5553c2a97900d4ecfc0cca10e54f1/docs/QWEN4_ARC140T_WINDOWS.md)

## 本机整理

- `strata-lab` 是旧实验的原始产物目录。日常运行 Qwen4 只需要当前服务目录及模型数据。还需要调研原始证据时，可先独立归档。
- `Strata-lab140t` 是 `Strata-intel-npu` 的 Git worktree。两处跟踪的提交都能从 GitHub 恢复。清理时先从旧 Git 仓库注销 worktree，再处理主检出。被忽略的构建、设备报告和旧模型运行配置需要独立保存才可原样恢复。
- 当前 Qwen4 需要 `Strata-arc140t-work`、`Strata-data-qwen4-140t` 和 `Strata-data/models/Qwen4-35B-A3B-GGUF`。原始 GGUF 目录里有运行时直接读取的 PLE 分片。
