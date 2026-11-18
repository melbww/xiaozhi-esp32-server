# standalone — 单模块部署

这个目录是**只有 `xiaozhi-server` 一个进程**时的启动入口。没有智控台、没有数据库。

| 文件 | 作用 |
|---|---|
| `standalone.sh` | `up` / `build` / `down` / `status` / `logs` / `restart` / `check` |
| `compose.standalone.yml` | 单个容器的编排（`Dockerfile-server` 构建，挂 `data/`、`models/`、`tmp/`） |
| `config.example.yaml` | `data/.config.yaml` 的模板，含必须固定的 `auth_key` |

完整步骤、资源要求、验证方式和常见坑见
[`../docs/standalone-deployment.md`](../docs/standalone-deployment.md)。

## 最短路径

```sh
# 1. 配置
cp my_explorations/standalone/config.example.yaml main/xiaozhi-server/data/.config.yaml
$EDITOR main/xiaozhi-server/data/.config.yaml      # auth_key / websocket / vision_explain / api_key

# 2. 检查配置能加载、selected_module 都找得到
my_explorations/standalone/standalone.sh check

# 3. 构建并启动
my_explorations/standalone/standalone.sh up

# 4. 看日志
my_explorations/log-viewer/log-viewer.sh start
open http://127.0.0.1:8007/logs.html
```

## 目录被挂到容器里的位置

| 宿主机 | 容器内 | 说明 |
|---|---|---|
| `main/xiaozhi-server/data` | `/opt/xiaozhi-esp32-server/data` | `.config.yaml`、`.memory.yaml`、`bin/` 固件 |
| `main/xiaozhi-server/models/snakers4_silero-vad` | 同名 | 本地 VAD 模型 |
| `main/xiaozhi-server/models/SenseVoiceSmall` | 同名 | 本地 ASR 模型（约 900MB） |
| `main/xiaozhi-server/tmp` | `/opt/xiaozhi-esp32-server/tmp` | `server.log`、临时音频、拍照 |

## 改了配置之后

- `data/.config.yaml` → `standalone.sh restart`（容器重建，约 5 秒，已建立的 WS 连接会断，设备自动重连）。
- 改了 Python 代码 → `standalone.sh up`（会重新 build）。

## 为什么不用上游的 `docker-compose.yml`

上游那份用 `ghcr` 镜像并默认挂 `./data`、`./models/SenseVoiceSmall`，但只挂了 ASR 模型，
VAD 模型（`models/snakers4_silero-vad/src/silero_vad/data/silero_vad.onnx`）不在镜像里，
容器内会加载失败。这里改成从本仓库 `Dockerfile-server` 构建，两个模型都挂上，
保证跑的是你改过的代码。
