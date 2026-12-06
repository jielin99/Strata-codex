# Windows 11 Arc 140T 双引擎验证

2026-12-06 在同一台 ThinkPad 上测试。硬件为 Core Ultra 9 285H、Intel Arc 140T 和 64 GB RAM，驱动为 `32.0.101.8991`。分支基于 Strata `v0.2.28`，测试使用 oneAPI 2026.1 和 Level Zero，两个引擎均报告 `0.1.75.0`。

## 配置

| 模型与量化 | 编译形状 | 上下文上限 | 提示词分块 | 草稿及图片 |
| --- | --- | ---: | ---: | --- |
| Qwen4-35B-A3B `UD-IQ4_XS` | `q4_lite` | 131,072 | 4096 | 内嵌 MTP `K=2`，CPU 识图 |
| Qwen3.8-Flash-Next `UD-IQ3_XXS` | `flash_next` | 131,072 | 1024 | MTP `K=2`，纯文本 |

同一套 SYCL 源码按两种形状分别编译。Qwen4 的主干有 40 层，隐藏宽度 2048，每层 256 个专家。Flash-Next 为 48 层、2560 和 512 个专家。加载时引擎会核对模型元数据和编译形状。日常服务使用 `q4_lite` 和 `127.0.0.1:8088`，保留融合 XMX、尾部及消息边界检查点。Qwen3.8 的三个实验开关只配置在其专用启动项中。[Qwen4 安装及运行手册](QWEN4_ARC140T_WINDOWS.md)

## Qwen3.8 的优化与限制

- `b995cc3b6` 增加可选的 `STRATA_SYCL_EXPERT_VMM=1`。单块 35 GiB 的 Level Zero 分配失败。独立探针用 4 GiB 分块实际写满 42 GiB，连续三轮读回校验通过。在 Strata 中，用 1 GiB 物理块映射连续虚拟地址，尾块按 2 MiB 对齐。
- 固定 128K 上限时，扩容将专家缓存从 31.04 GiB、16,330 槽提高到 36.64 GiB、19,227 槽。锁定 6 GiB CPU 专家缓存时，三条短文的加权解码从 5.09 提升到 5.28 tok/s。该配置通过短请求、1,542 token 跨分块输入和 API 卸载重载。
- `9ed55b98b` 移植了两个可选的 HC 解码内核路径。`STRATA_GR_DOWN_V2=1` 按窗口 token 数编译 down 内核，减少同时占用寄存器的权重。`STRATA_GR_UP_EPI=1` 将 up 内核的收尾运算移到行循环之后。两轮微基准覆盖 1–8 token 窗口、残差更新和注入的 32 种组合，各配置的输出哈希一致。两项同时开启后，1–4 token 窗口的 HC 读取平均耗时从 402 µs 降到 299 µs。

| HC 端到端对照 | 基线 | 两项同时开启 |
| --- | ---: | ---: |
| 128K、分块专家缓存、动态交换 | 5.13 tok/s | 5.58 tok/s（+8.8%） |
| 128K、相同的 18,869 个 GPU 专家槽、关闭动态交换 | 4.95 tok/s | 5.25 tok/s（+6.2%） |

每组速度按两条英文和一条中文请求的总生成量除以总解码时间计算，每条生成 100 token。固定专家放置时，三条短文和两条校验请求的输出逐字一致。HC 优化版还正确读入 1,542 token 并返回 `BLUEORCHID`。日常可选配置保留动态交换。

旧实验的约 9.49 tok/s 来自同一硬件的 `GSQ-RCO-IQ3_XXS`、48K、`k8v4` 和 MTP `K=4`。当时 GPU 可直接访问锁页内存中的缺失专家。现有 Unsloth 权重在 128K 和 64K 的完整锁页镜像试验中都遇到预填充工作区分配失败。128K 下将镜像限制到 5.86 GiB 仍在该阶段失败，首条错误是 Level Zero `UR_RESULT_ERROR_OUT_OF_RESOURCES`，随后报告 `prefill: GEMM scratch does not fit`。

### 复现 Qwen3.8 配置

在已加载 oneAPI 的 Windows CMD 中，从仓库根目录单独编译 Flash-Next 引擎。

```bat
cmake -S engine\sycl -B build-flash-next-arc140t -G Ninja ^
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER=icx -DCMAKE_CXX_COMPILER=icx ^
  -DSTRATA_GEOMETRY=flash_next -DSTRATA_SYCL_AOT= -DSTRATA_SYCL_I8_ESIMD=OFF ^
  -DSTRATA_SYCL_NO_ONEMKL=ON -DSTRATA_SYCL_PARITY=OFF
cmake --build build-flash-next-arc140t --target strata --parallel 4
build-flash-next-arc140t\strata.exe --geometry
build-flash-next-arc140t\strata.exe --probe-device
```

在同一目录保留四个 `UD-IQ3_XXS` GGUF 分片。从第一片运行 `terminal/tools/iq_pack.py --gguf <第一片> --out <pack目录> --compat-bf16`，将第一片用于 `--native`，第四片用于 `--ple-gguf`。使用 `terminal/data/expert-profile.bin` 和已经准备好的 Flash-Next MTP 运行时。

写入 Flash-Next 运行配置的主要参数如下。将 `exe` 指向本节编译的引擎，另填 `--pack`、`--native`、`--ple-gguf`、`--expert-profile` 和 `--mtp` 所需路径。

```text
--max-context 131072 --kv-resident 131072 --kv int8 --prefill 1024
--expert-cache auto --mmap-experts --resident-budget-gib 6 --pcie-frac 0
--no-prefill-borrow --vram-reserve-mib 1536 --spec 2 --spec-min-p 0.5
```

配置的 `env` 值使用 JSON 字符串。Level Zero 选择 `ONEAPI_DEVICE_SELECTOR=level_zero:gpu`，使用 `SYCL_UR_USE_LEVEL_ZERO_V2=0`、`ZES_ENABLE_SYSMAN=1` 和 `UR_L0_ENABLE_RELAXED_ALLOCATION_LIMITS=1`。本机共享内存路径使用 `STRATA_UMA=1`、`STRATA_WINDOW_SYNC=1`、`STRATA_VERIFY_STEPPED=1`、`STRATA_VERIFY_HOST_UNCACHED=1`、`STRATA_VERIFY_PIPE=0` 和 `STRATA_VERIFY_NO_HOST=0`。在这个配置中启用 `STRATA_SYCL_EXPERT_VMM=1`、`STRATA_GR_DOWN_V2=1` 和 `STRATA_GR_UP_EPI=1`。测试服务监听 `127.0.0.1:8089`，通过引擎日志核对 Arc 140T、分块专家缓存、MTP 和实际分块大小。

## Qwen4 重编回归

将原有 Qwen4 引擎与从 `9ed55b98b` 单独编译的 `q4_lite` 引擎对照。两组使用相同的 `UD-IQ4_XS` 权重、INT8 KV 和 10,240 个 GPU 专家槽，配置关闭上述三个实验开关。

14 项配对请求的输出逐字一致，覆盖六条中英文生成、三条并发提交、红蓝方块 CPU 识图、卸载重载后的校验，以及长文冷读和热读。冷读实际读入 32,773 token。热读复用 28,928 token，重读 3,845 token，两次检索均返回预期校验码。反序复测的五项输出也逐字一致。

| 性能指标（原版 → 重编版） | 原版先跑 | 重编版先跑 |
| --- | ---: | ---: |
| 短文加权解码 | 15.24 → 15.55 tok/s | 16.11 → 15.45 tok/s |
| 32K 冷读首字 | 184.7 → 194.3 秒 | 183.4 → 182.5 秒 |
| 32K 热读首字 | 24.3 → 26.5 秒 | 24.7 → 23.5 秒 |

两轮性能变化方向相反。测试结束后恢复了原版 Qwen4 服务，二进制 SHA-256 与测试前一致，本地 API 的算术校验返回 `42`。更早的 122,886 token 冷热验证采用已部署引擎和另一份近满长度测试输入。[近 128K 测试记录](QWEN4_ARC140T_WINDOWS.md#长提示词组合复验)
