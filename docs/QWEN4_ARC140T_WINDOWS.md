# 在 Windows 11 的 Arc 140T 上验证 Qwen4-35B-A3B

适用机器为 Core Ultra 9 285H、Arc 140T（PCI `8086:7d51`）、64 GB 内存的 ThinkPad。这个分支基于上游
`v0.2.28`。首次目标是在笔记本上编译本地 SYCL 引擎，并复用已有的 Qwen4-35B-A3B
`UD-IQ4_XS` 完成纯文本推理。
旧版的 [140T 实验](https://github.com/jielin99/Strata-codex/blob/lab/140t/lab/analysis/closing.md) 实测的是
Qwen3.8-Flash-Next。这里沿用旧版的 Level Zero 适配器和较小的提示词分块，并已完成本手册末尾的真机验收。

## 1. 克隆并确认工具

在 Windows CMD 中执行。需要 Intel 显卡驱动、Visual Studio 2022 Build Tools（C++ 工作负载和 Windows SDK）、
Intel oneAPI DPC++ 编译器 2026.1 或更新版、CMake、Ninja 和 64 位 Python 3.12。把模型和准备文件放在 SSD 上。

```bat
git clone --branch local-v0.2.28-arc140t --single-branch https://github.com/jielin99/Strata-codex.git Strata-arc140t
cd /d Strata-arc140t
set "VS2022INSTALLDIR=C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools"
call "C:\Program Files (x86)\Intel\oneAPI\setvars.bat" intel64 vs2022
set "ONEAPI_DEVICE_SELECTOR=level_zero:gpu"
set "SYCL_UR_USE_LEVEL_ZERO_V2=0"
where icx
where cmake
where ninja
sycl-ls
```

如果工具装在其他目录，修改上面两处路径。`sycl-ls` 应列出一个 `[level_zero:gpu]` 设备，名称含
`Arc(TM) 140T`。每次新开 CMD 后重新加载 oneAPI 环境。

## 2. 编译并检查本地引擎

```bat
cmake -S engine\sycl -B build-qwen4-arc140t -G Ninja ^
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER=icx -DCMAKE_CXX_COMPILER=icx ^
  -DSTRATA_GEOMETRY=q4_lite -DSTRATA_SYCL_AOT= -DSTRATA_SYCL_I8_ESIMD=OFF ^
  -DSTRATA_SYCL_NO_ONEMKL=ON -DSTRATA_SYCL_PARITY=OFF
cmake --build build-qwen4-arc140t --target strata --parallel 4
build-qwen4-arc140t\strata.exe --geometry
```

最后一条应输出 `q4_lite`。留空的 `STRATA_SYCL_AOT` 让 140T 的驱动现场编译 SPIR-V。官方 Windows
SYCL 构建脚本默认生成 Arc Pro B70 的 GPU 代码。

## 3. 预检、准备模型和启动

在同一 CMD 运行。`--check` 检查 Windows PCI ID 和 Level Zero 枚举，然后让指定的引擎通过
`--probe-device` 在 Arc 140T 上执行一个小内核，确认设备和 `q4_lite` 形状。升级到带此预检的分支后先按第 2 节重建引擎。

```bat
set "STRATA140T_ENGINE=%CD%\build-qwen4-arc140t\strata.exe"
set "STRATA140T_DATA=%CD%\..\Strata-data-qwen4-140t"
call START-HERE.bat --backend sycl --family qwen4-35b-a3b --prebuilt "%STRATA140T_ENGINE%" --check
```

预检通过后，运行下面的安装命令。将目录替换为放有
`00001-of-00002.gguf` 权重分片和 `00002-of-00002.gguf` PLE 分片的路径。准备文件约需额外 23 GB。
旧版的 Qwen3.8-Flash-Next `IQ4_XS` 文件与 Qwen4 不兼容。

```bat
call START-HERE.bat --setup --backend sycl --family qwen4-35b-a3b --model UD-IQ4_XS ^
  --prebuilt "%STRATA140T_ENGINE%" --data-dir "%STRATA140T_DATA%" ^
  --gguf-dir "D:\models\Qwen4-35B-A3B\UD-IQ4_XS" --context 8192 ^
  --host 127.0.0.1 --port 8088 --yes --no-browser
```

想先准备再启动时加 `--no-start`，然后在已加载 oneAPI 的 CMD 中运行 `terminal\run-qwen4-35b-a3b-ud-iq4_xs.bat`。
首次启动会编译 GPU 内核。安装沿用上游的权重校验、分片准备和本地 API 服务。

首次配置关闭看图、MTP 和 Loop，设为 8K 上下文、512 token 提示词分块。引擎为 Windows 共享内存保留
系统余量。此配置在填充缓存时从 GGUF 按需读取专家，运行所需的专家需要全部装入 GPU 缓存。

## 4. 真机验收

服务启动后，在另一个 CMD 先列出模型，再发两条独立短请求。

```bat
curl.exe --fail --max-time 30 http://127.0.0.1:8088/v1/models
curl.exe --fail --max-time 300 http://127.0.0.1:8088/v1/chat/completions ^
  -H "Content-Type: application/json" ^
  --data-raw "{\"model\":\"qwen4-35b-a3b-ud-iq4_xs\",\"messages\":[{\"role\":\"user\",\"content\":\"What is 17 plus 25? Answer with the number only.\"}],\"temperature\":0,\"reasoning_effort\":\"off\",\"max_tokens\":32}"
curl.exe --fail --max-time 300 http://127.0.0.1:8088/v1/chat/completions ^
  -H "Content-Type: application/json" ^
  --data-raw "{\"model\":\"qwen4-35b-a3b-ud-iq4_xs\",\"messages\":[{\"role\":\"user\",\"content\":\"Name the capital of Japan in one word.\"}],\"temperature\":0,\"reasoning_effort\":\"off\",\"max_tokens\":32}"
```

- 两条请求应连续返回合理文本。再发送一条超过 512 token 的提示词，确认能读完整并生成回答。
- 重启服务并重复短请求，检查引擎日志中的设备名、共享内存预算、专家缓存和超时记录。
- 如果失败，记录 `git rev-parse HEAD`、`sycl-ls`、`icx --version`、失败阶段和对应日志尾部。
  枚举失败先查 oneAPI 环境和驱动。构建失败保留首条编译错误。加载或连续请求失败时先保留本轮参数和日志。
- 内存不足时可尝试更小的 `UD-IQ3_XXS`，需要该量化自己的权重分片，两种量化可以共用 PLE 分片。
- 纯文本基线通过后，再单独尝试 `UD-Q4_K_XL` 或更长上下文，每次只改一项并重复同一组请求。

## 5. 已验证的 ThinkPad 基线

- Windows 11，Core Ultra 9 285H，64 GB RAM，Arc 140T 驱动 32.0.101.8826。
- Visual Studio 2022 Build Tools 17.14.41、Windows SDK 10.0.26100、oneAPI 2026.1.1、CMake 4.4.4、Ninja 1.13.2、Python 3.12.10。引擎版本 0.1.75.0，几何形状 q4_lite。
- 两份已有的 UD-IQ4_XS GGUF 分片通过 SHA-256 校验，准备文件约 20.7 GB。缺少可选的 mmproj-BF16.gguf 时，安装继续并保持纯文本配置。
- Level Zero 枚举和 START-HERE.bat --check 均通过。引擎日志显示 6 GiB 系统余量、约 40 GiB 共享内存预算，以及已全部填充的 10,240 个专家缓存槽（16.25 GiB）。
- 本地 API 连续返回 42 和 Tokyo。第三条请求完整读入 1,261 个 token 后返回末尾标记 BLUEORCHID。服务重启后返回 63，模型列表仍报告 8,192 token 上下文。

### 可选 CPU 识图

在加载了 Visual Studio 构建环境的 CMD 中编译 CPU 编码器，并将它放到 `strata.exe` 所在目录。

```bat
cmake -S terminal\tools\vision -B build-vision-cpu -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build-vision-cpu --target strata-vision --parallel 4
for %I in ("%STRATA140T_ENGINE%") do copy "build-vision-cpu\bin\strata-vision.exe" "%~dpIstrata-vision.exe"
```

在第 3 节的安装命令中加入 `--vision cpu --gguf-file "mmproj=D:\models\mmproj-BF16.gguf"`，并将路径改为已下载的 BF16 视觉权重。文件约 903 MB，安装会核对 SHA-256。[Unsloth 的视觉权重](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/blob/main/mmproj-BF16.gguf)

本机 128K 配置使用 8 线程在 CPU 上编码图片，Qwen4 仍由 Arc 140T 推理。通过本地 API 分别上传红色和蓝色方块，均正确识别，端到端耗时 4.2 和 3.8 秒。随后的文本请求正确返回 `42`，10,240 个专家槽仍全部填满。

### Arc 140T 连续生成

配置启用分段验证（STRATA_VERIFY_STEPPED=1）。专家全部驻留时，引擎先读入 PLE 行并设置就绪标志，再启动验证图。这处理了实测中生成时首个 PLE 标志等待超时并返回 HTTP 503 的情况。已有安装可在运行配置的 env 中加入该变量并重启，或重新执行第 3 节的安装命令。

### 128K 推测解码

对 `UD-IQ4_XS`，用第 3 节的安装命令加 `--mtp on`，并把 `--context` 改为 `131072`。安装从已有的第一份 GGUF 分片提取 MTP 层，另写约 0.62 GB 的运行文件。草稿窗口为 `K=2`，使用中日韩词表子集。开启 MTP 时，Windows 识别的物理内存总量达到 60 GiB 则默认采用 2048 token 分块，容量较小的机器默认采用 1024。关闭 MTP 时默认分块为 512 token。

`--arc-prefill 1024` 可单独指定较小的提示词分块，也可用 `--arc-prefill 2048` 在关闭 MTP 时使用同样的分块做对照。引擎启动时还会检查剩余内存，并在预填充缓冲区放不下时尝试较小的分块。

每代新 MTP 缓存有独立目录和完整性清单。重新运行安装时会校验运行文件，内容受损时生成新一代缓存。已经运行的服务可以继续使用它启动时的那一代。随包的中日韩子词表与验证过的词表指纹配对，其他词表使用完整的 MTP 输出词表。

同一台 64 GB ThinkPad 上，固定 128K 上限的两条英文和一条中文请求各生成 128 token。开启 MTP 并采用 1024 分块后，生成速度从 10.3、10.4、10.4 tok/s 提升至 14.7、13.3、13.6 tok/s。三条请求的贪心解码文本逐字一致。一条 1,261 token 的提示词回归中，两次都返回预期标记，请求从 23.9 秒缩短为 18.5 秒。

固定 128K 上下文上限和 MTP `K=2`，在同一台机器上用两份无前缀缓存的输入对比分块。8,191 token 的首字延迟从 113.7 秒降至 83.8 秒，32,759 token 从 442.8 秒降至 325.1 秒。两种分块都返回了预期标记，各方案的 10,240 个专家缓存槽均已填满。1024 分块下也复测了 `K=3`，三条中英文请求的生成速度与 `K=2` 基本持平，贪心解码文本逐字一致。

同一台机器使用新版 q4_lite 引擎进一步比较了 2048 和 4096 分块。两轮均保留 128K 上限、MTP `K=2` 和全部 10,240 个专家槽，冷输入在每轮使用完全相同的文本。

| 实际输入 | 2048 分块首字延迟 | 4096 分块首字延迟 | 首字耗时减少 |
| --- | ---: | ---: | ---: |
| 8,191 token | 91.3 秒 | 70.7 秒 | 22.6% |
| 32,759 token | 329.5 秒 | 272.8 秒 | 17.2% |

两轮均返回预期标记。可用 `--arc-prefill 4096` 为这台机器启用长提示词配置。切换后重启服务，三条中英文贪心回复和 1,261 token 请求均与基线一致。三条短请求的生成速度为 14.2、12.9、12.8 tok/s。128K 是本轮设置的上下文上限，表中给出实际读入的长度。

4096 分块另外完整读入了 65,546 个冷输入 token，成功找回输入开头和中部各一条记录里的校验码。首字延迟为 542.6 秒，读入速度为 120.8 tok/s。14 个 WDDM 样本中，引擎进程的共享 GPU 内存用量约为 22.9 GiB，预算约为 46.7 GiB，系统可用物理内存为 27.0–27.3 GiB。

同一配置通过了 122,886 token 的双位置检索。冷请求正确返回两个校验码，首字延迟 1090.1 秒，读入 113.9 tok/s。只交换末尾指令中的校验码顺序后，模型复用了 114,944 个 token，重新读入 7,942 个 token，首字延迟为 85.8 秒，两处校验码仍正确。

在另一个进程持有约 8 GiB Arc 共享 GPU 内存时，重新加载 4096 分块和 128K 配置。启动后系统可用物理内存约为 19.3 GiB，Strata 仍填满 10,240 个专家槽。1,251 token 的冷请求返回同一校验码，释放这笔分配后，短请求正确返回 `63`。这次分配期间引擎仍有余量，未触发缩小分块。

复测时对每个配置使用独占 GPU 的新服务实例。以下命令记录首字延迟、生成速度、缓存命中、提示词和回复的 SHA-256。提供 UTF-8 提示词文件与预期答案时，可复测实际长度的冷输入。

```bat
terminal\.venv\Scripts\python.exe terminal\tools\bench_arc140t.py --url http://127.0.0.1:8088/v1 --cold
terminal\.venv\Scripts\python.exe terminal\tools\bench_arc140t.py --input long-prompt.txt --expect BLUEORCHID --cold
terminal\.venv\Scripts\python.exe terminal\tools\bench_arc140t.py --length 32768 --cold
```

冷热对照可以用两份共享长前缀的提示词文件。第一份加 `--cold`，第二份加 `--min-reused N`，由实际缓存命中数验证门槛。脚本将答复或缓存验证的失败原因保存在 JSON 记录中。

固定 4096 分块和 128K 上限，用两份相同的约 8K 输入对照 `--prompt-cache-tail`。第一条为冷请求，第二条只改末尾指令。基线热请求重新读入全部 8,192 token，首字延迟 66.4 秒。尾部检查点复用了 4,352 token，只读入 3,840 token，首字延迟 37.7 秒，两组都返回新标记。两组冷请求分别耗时 69.4 和 67.6 秒才返回首字。

### 专家内核微基准

在第 2 节使用的 oneAPI CMD 环境中，用 `-DSTRATA_SYCL_EXPERT_BENCH=ON` 重新配置同一个 q4_lite 构建目录，再构建 `native_expert_bench` 目标。它读取第一份原始 GGUF 分片，比较指定层和解码窗口的专家内核耗时与输出。

```bat
native_expert_bench.exe <shard1.gguf> 0,1,39 16 2 0 8 40
```

这三个层的 IQ4_XS/Q4_K 专家在两种内核下逐位一致。两 token 窗口中，模式 8 的端到端内核耗时为基线模式 0 的 1.5–1.9 倍，因此此机器保留模式 0。微基准的 GB/s 按参与计算的权重字节和耗时折算。

预填充可用同一构建目录的 `xmx_group_parity` 目标校验融合 XMX。运行 `xmx_group_parity.exe 128 16` 时，测试用编译时的 q4_lite 形状和随机量化块比较融合路径与 Windows 引擎的逐专家稠密 XMX 路径。在这台 Arc 140T 上，IQ4_XS gate/up 和 Q4_K down 的输出在该测试中逐元素一致，内核吞吐分别为基线的 1.24 倍和 1.15 倍。

4096 分块的 8,191 token 冷输入筛选中，首字延迟的两次基线是 67.5 秒和 71.3 秒。关掉 256-token 短首块时为 62.8 秒，采用融合 XMX 时为 60.8 秒。两条候选分别测试，均返回预期标记。

同批 32,759 token 冷输入对照保留 4096 分块、128K 上限和全部专家槽。基线首字延迟为 260.6 秒，启用融合 XMX 为 246.3 秒，同时关掉短首块为 243.6 秒，三组都返回 `SAPPHIRE`。单开 XMX 的首字延迟降低 5.5%。此轮结果支持优先复测单开 XMX。

稠密解码另测了 `STRATA_MMVQ_WIDE_K_RPW=2` 和 `=4`，固定 128K 上限与 MTP `K=2`。三条中英文短请求各生成 128 token，贪心文本与两轮基线逐字一致。基线为 14.9、13.7、13.7 tok/s，设为 2 时为 14.9、13.7、13.8 tok/s，设为 4 时为 12.3、10.9、11.1 tok/s。本机保留引擎默认的每子组行数。

### 长提示词组合复验

在这个 64 GB Windows 配置中，可在运行配置的 `env` 内添加 `"STRATA_PF_XMX": "2"`，在 `args` 内添加 `"--prompt-cache-tail"`，采用已验证的融合预填充和额外尾部检查点。保留 `--arc-prefill 4096`、128K 上限与 MTP `K=2`，修改后重启服务。重新运行安装会保留这两项手动配置。

使用同一份 65,546 token 冷输入，组合配置将首字延迟从 542.6 秒降到 515.3 秒，读入速度从 120.8 提升到 127.2 tok/s。随后只交换末尾指令中的校验码顺序，实际复用 61,696 token，重新读入 3,850 token，首字延迟 35.9 秒。两次校验码均正确，另外三条中英文贪心回复与基线逐字一致，1,261 token 的请求也返回预期标记。

在同一组合上，还可在 `env` 内添加 `"STRATA_CACHE_MESSAGE_BOUNDARY": "1"`，保留长对话中最后一条用户消息之前的检查点。使用同一组 8,995 token 多轮消息，只编辑最后一条用户消息，新增开关将重读量从 547 降到 34 token，首字延迟从 8.4 降到 1.7 秒，两组都正确返回校验码。两组冷请求的首字延迟分别为 69.6 和 68.0 秒。

在正式服务上，用与前述近 128K 对照相同的 122,886 token 冷输入，融合配置将首字延迟从 1,090.1 降到 1,016.5 秒，读入速度从 113.9 提升到 120.9 tok/s。保留默认六个检查点时，末尾交换校验码的热请求复用 114,944 token，重读 7,942 token，首字延迟从 85.8 降到 78.6 秒。两次回复均与对应基线逐字一致。

为了在满长度对话中保住尾部检查点，这台 64 GB 机器在运行配置的 `args` 中再加 `"--prompt-cache", "10"`。使用相同的两份请求，热请求复用 119,040 token，重读量降至 3,846 token，首字延迟降至 45.4 秒。此轮实际保留了 9 个检查点。冷读首字延迟为 982.0 秒，两条回复与基线逐字一致，压测后系统仍有约 24.9 GiB 可用物理内存。较大的缓存上限用于保留检查点，冷读速度以每轮实测为准。配置中的 `env` 项和手动添加的引擎参数均可随同模型的重新安装保留。

测速请求使用 `reasoning_effort: "off"`。如果应用的简单问答也只需要最终答案，可以逐条请求传入同一参数。在本机的算术和地理短问答中，两种模式均答对。关闭思考后分别少生成 17 和 16 个思考 token，端到端耗时从 8.8 和 4.7 秒降到约 1.8 秒。
