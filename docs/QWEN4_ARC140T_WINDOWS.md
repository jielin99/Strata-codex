# 在 Windows 11 的 Arc 140T 上验证 Qwen4-35B-A3B

适用机器为 Core Ultra 9 285H、Arc 140T（PCI `8086:7d51`）、64 GB 内存的 ThinkPad。这个分支基于上游
`v0.2.28`。首次目标是在笔记本上编译本地 SYCL 引擎，并复用已有的 Qwen4-35B-A3B
`UD-IQ4_XS` 完成纯文本推理。
旧版的 [140T 实验](https://github.com/jielin99/Strata-codex/blob/lab/140t/lab/analysis/closing.md) 实测的是
Qwen3.8-Flash-Next。这里沿用旧版的 Level Zero 适配器和较小的提示词分块，等待本版真机验证。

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

在同一 CMD 运行。`--check` 检查 Windows PCI ID、Level Zero 枚举和引擎形状。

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

想先准备再启动时加 `--no-start`，然后在已加载 oneAPI 的 CMD 中运行安装输出指定的启动脚本。
首次启动会编译 GPU 内核。安装沿用上游的权重校验、分片准备和本地 API 服务。

首次配置关闭看图、MTP 和 Loop，设为 8K 上下文、512 token 提示词分块。引擎为 Windows 共享内存保留
系统余量，缓存放不下的专家可以从 SSD 读取。

## 4. 真机验收

服务启动后，在另一个 CMD 先列出模型，再发两条独立短请求。

```bat
curl.exe --fail --max-time 30 http://127.0.0.1:8088/v1/models
curl.exe --fail --max-time 300 http://127.0.0.1:8088/v1/chat/completions ^
  -H "Content-Type: application/json" ^
  --data-raw "{\"model\":\"qwen4-35b-a3b-ud-iq4_xs\",\"messages\":[{\"role\":\"user\",\"content\":\"What is 17 plus 25? Answer with the number only.\"}],\"temperature\":0,\"max_tokens\":32}"
curl.exe --fail --max-time 300 http://127.0.0.1:8088/v1/chat/completions ^
  -H "Content-Type: application/json" ^
  --data-raw "{\"model\":\"qwen4-35b-a3b-ud-iq4_xs\",\"messages\":[{\"role\":\"user\",\"content\":\"Name the capital of Japan in one word.\"}],\"temperature\":0,\"max_tokens\":32}"
```

- 两条请求应连续返回合理文本。再发送一条超过 512 token 的提示词，确认能读完整并生成回答。
- 重启服务并重复短请求，检查引擎日志中的设备名、共享内存预算、专家缓存和超时记录。
- 如果失败，记录 `git rev-parse HEAD`、`sycl-ls`、`icx --version`、失败阶段和对应日志尾部。
  枚举失败先查 oneAPI 环境和驱动。构建失败保留首条编译错误。加载或连续请求失败时先保留本轮参数和日志。
- 内存不足时可尝试更小的 `UD-IQ3_XXS`，需要该量化自己的权重分片，两种量化可以共用 PLE 分片。
- 纯文本基线通过后，再单独尝试 `UD-Q4_K_XL` 或更长上下文，每次只改一项并重复同一组请求。
