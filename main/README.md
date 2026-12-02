# 技术文档：`xiaozhi-server`（standalone-cloud 分支）

本分支只保留**单模块(standalone)部署**所需的代码。上游文档里的
`manager-api`（Java 智控台）、`manager-web` / `manager-mobile`、MySQL、Redis、
`digital-human` 均已移除，对应的 Python 代码路径（从 API 拉配置、设备绑定、
聊天记录上报）也一并删掉了。

> 想看完整系统架构（智控台、数据库、各模块数据流），请用上游仓库或本仓库的
> `pg4` 分支；本文件只描述现在这个精简仓库。

## 1. 目录

```text
main/xiaozhi-server/
├── app.py                  # 进程入口：加载配置、起 WS(:8000) 与 HTTP(:8003)
├── config.yaml             # 默认配置（provider 全量样例）
├── data/.config.yaml       # 本地覆盖 + 密钥（gitignored，必须存在）
├── config/
│   ├── config_loader.py    # config.yaml + data/.config.yaml 合并
│   ├── logger.py           # loguru 配置
│   └── settings.py         # 启动前检查配置文件
├── core/
│   ├── websocket_server.py # WS 服务 + token 鉴权 + 配置热重载
│   ├── http_server.py      # OTA(/xiaozhi/ota/) + 视觉(/mcp/vision/explain)
│   ├── connection.py       # 单个设备连接：串起 VAD→ASR→LLM→TTS
│   ├── auth.py             # HMAC token 签发/校验
│   ├── providers/          # vad / asr / llm / vllm / tts / memory / intent / tools
│   └── handle/             # 各协议消息的处理函数
├── plugins_func/functions/ # function_call 插件（天气/新闻/音乐/搜索…）
├── models/                 # 本地模型：snakers4_silero-vad、SenseVoiceSmall
├── music/                  # play_music 插件的音频目录
└── tmp/                    # 运行日志 server.log、ASR/TTS 临时文件
```

## 2. 一次对话经过哪些组件

```text
设备上行音频(opus)
  └─ VAD        判定说话开始/结束（SileroVAD，本地）
      └─ ASR    语音转文本（FunASR 本地 / 云端 ASR provider）
          └─ Intent / function_call  决定是直接回答还是调用工具
              ├─ 工具（天气、新闻、音乐、MCP、IoT…）
              └─ Memory 查询长期记忆（nomem / mem_local_short / powermem…）
                  └─ LLM  生成回复（任意 OpenAI 兼容接口）
                      └─ TTS 流式合成音频（EdgeTTS / Doubao / …）
                          └─ 设备下行音频
```

模块用 `selected_module` 选择，实际实现在 `core/providers/<模块>/`，
再由 `core/utils/modules_initialize.py` 按 `type` 实例化。

## 3. 两个端口

| 端口 | 路由 | 鉴权 |
|---|---|---|
| 8000 | `WS /xiaozhi/v1/` | `server.auth.enabled` 时的 HMAC Bearer token |
| 8003 | `GET/POST /xiaozhi/ota/` | **无**。这也是它必须被网络边界保护的原因 |
| 8003 | `GET /xiaozhi/ota/download/{filename}` | **无**（仅 `data/bin/*.bin`） |
| 8003 | `GET/POST /mcp/vision/explain` | Bearer token（调试后门已移除） |

详见 `my_explorations/docs/standalone-cloud-auth.md`。

## 4. 配置从哪来

只有两处，按层合并（`data/.config.yaml` 覆盖 `config.yaml`）：

```python
# config/config_loader.py
config = merge_configs(default_config, custom_config)
```

没有远程配置源。进程启动时读一次并缓存；运行中改文件后，设备侧发
`{"type":"server","action":"update_config"}` 会在当前连接上重建组件，
彻底生效需要重启容器（`standalone.sh restart`）。

`server.auth_key` 在 `app.py` 里兜底：未配置时随机生成并在日志里告警。

## 5. 数据落在哪

| 数据 | 位置 | 说明 |
|---|---|---|
| 记忆（mem_local_short） | `data/.memory.yaml` | 明文，不要放进任何 web 目录 |
| 记忆（powermem） | 默认 SQLite（`vector_store.provider: sqlite`） | 放到持久卷上 |
| 日志 | `tmp/server.log` | 工具调用（`工具调用:` / `工具结果:`）也写在这里 |
| 临时音频 | `tmp/` | `delete_audio: true` 时用完即删 |
| 固件 | `data/bin/<model>_<version>.bin` | 由 OTA 下载接口提供 |

没有聊天记录数据库：`log-viewer` 直接读 `server.log` 并按照 `session_id` 归组。

## 6. 测试

```sh
cd main/xiaozhi-server
pip install -r requirements.txt pytest pytest-asyncio freezegun
touch data/.config.yaml
python -m pytest -q
```

需要真实模型/联网的用例（FunASR 权重、EdgeTTS、天气 API）在无网络或未下载
模型的机器上会 skip 或 fail；其余单元测试不依赖外部服务。
