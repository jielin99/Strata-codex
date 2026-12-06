# Strata × Arc 140T

这个分支基于 Strata `v0.2.28`，在 Windows 11 ThinkPad（Core Ultra 9 285H、Intel Arc 140T、64 GB RAM）上验证了两套 128K 配置。日常使用 Qwen4-35B-A3B `UD-IQ4_XS`，支持文本推理和 CPU 识图。另可用独立的 `flash_next` 引擎运行 Qwen3.8-Flash-Next `UD-IQ3_XXS`。

## 适配内容

- 本地编译 Windows SYCL `q4_lite` 引擎，通过 Level Zero 预检。真机运行时使用共享内存，10,240 个专家全部驻留。
- 复用两份已有 GGUF 分片，分别提供模型权重和 PLE。安装可从权重中提取 MTP 草稿层，准备文件预留约 23 GB SSD 空间。
- 本机采用 MTP `K=2`、4096 token 分块、融合 XMX，以及尾部和消息边界检查点。缓存上限设为 10 个，减少修改长对话末尾时的重读。

## 快速启动

按[操作手册](docs/QWEN4_ARC140T_WINDOWS.md)前 3 节，在同一个 Windows CMD 中加载 oneAPI、编译引擎并通过 `START-HERE.bat --check`。然后将下面的 GGUF 路径替换为你的模型目录，生成 128K 运行配置。

```bat
call START-HERE.bat --setup --backend sycl --family qwen4-35b-a3b --model UD-IQ4_XS ^
  --prebuilt "%STRATA140T_ENGINE%" --data-dir "%STRATA140T_DATA%" ^
  --gguf-dir "D:\models\Qwen4-35B-A3B\UD-IQ4_XS" --context 131072 ^
  --arc-prefill 4096 --mtp on --host 127.0.0.1 --port 8088 --yes --no-start --no-browser
```

在 `terminal/strata-qwen4-35b-a3b-ud-iq4_xs.json` 的 `env` 中添加 `STRATA_PF_XMX=2` 和 `STRATA_CACHE_MESSAGE_BOUNDARY=1`，值使用 JSON 字符串。在 `args` 中追加 `"--prompt-cache-tail", "--prompt-cache", "10"`。启动并检查模型列表。

```bat
call terminal\run-qwen4-35b-a3b-ud-iq4_xs.bat
```

服务就绪后，在另一个终端运行 `curl.exe --fail http://127.0.0.1:8088/v1/models`。OpenAI 兼容接口的 Base URL 为 `http://127.0.0.1:8088/v1`。

需要读图时，按手册编译 CPU 版 `strata-vision.exe`，准备配套的 `mmproj-BF16.gguf`，并在安装时加 `--vision cpu`。CPU 负责图像编码，主模型仍在 Arc 140T 上运行。[CPU 识图步骤](docs/QWEN4_ARC140T_WINDOWS.md#可选-cpu-识图)

## 真机结果

| 同一台 ThinkPad 上的测试 | 基线 | 优化后 |
| --- | ---: | ---: |
| 三条中英文短请求的生成速度 | 10.3–10.4 tok/s | 13.8–15.1 tok/s |
| 122,886 token 冷请求首字延迟 | 1,090.1 秒 | 982.0 秒 |
| 同一长输入只改末尾指令的首字延迟 | 85.8 秒 | 45.4 秒 |
| 8,995 token 多轮对话只编辑最后一条消息的首字延迟 | 8.4 秒 | 1.7 秒 |

短请求、1,261 token 校验请求及近 128K 冷热校验均通过。测速请求关闭了思考。全新近 128K 输入仍需约 16 分钟才返回首字，复用历史对交互延迟的帮助最大。[配置细节与复现方法](docs/QWEN4_ARC140T_WINDOWS.md)

Qwen3.8 的可选 HC 优化在 128K 对照中将解码从 5.13 提高到 5.58 tok/s。用改动后的源码重编 Qwen4，14 项配对请求的输出逐字一致，包含 32K 冷热检索、并发提交、CPU 识图和重载。[双引擎配置、基准与回归范围](docs/ARC140T_WINDOWS_RESULTS.md)
