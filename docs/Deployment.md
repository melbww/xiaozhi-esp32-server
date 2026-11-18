# 单模块(standalone)部署

本分支推荐直接用一键脚本部署，步骤见
[`my_explorations/docs/standalone-deployment.md`](../my_explorations/docs/standalone-deployment.md)。

```sh
cp my_explorations/standalone/config.example.yaml main/xiaozhi-server/data/.config.yaml
# 改 auth_key / websocket / vision_explain / api_key
my_explorations/standalone/standalone.sh check   # 只校验配置
my_explorations/standalone/standalone.sh up      # 构建 + 启动
my_explorations/log-viewer/log-viewer.sh start   # http://127.0.0.1:8007/logs.html
```

## 为什么不直接照抄上游的 docker / 源码两种方式

- 上游 `main/xiaozhi-server/docker-compose.yml` 只挂 `models/SenseVoiceSmall`，
  默认的 `SileroVAD` 需要 `models/snakers4_silero-vad`，在干净机器上会加载失败；
  而且它拉的是 `ghcr` 上游镜像，不是本仓库改动后的代码。本分支用
  `my_explorations/standalone/compose.standalone.yml` + 仓库内 `Dockerfile-server` 构建。
- 上游源码部署把 `config.yaml` 复制成 `data/.config.yaml` 再改，这在本分支仍然适用；
  只是 `config.yaml` 本身就是完整样例，`data/.config.yaml` 只需要写覆盖项
  （见 `my_explorations/standalone/config.example.yaml`）。

## 资源与网络

- 本地 ASR（`FunASR` + `SenseVoiceSmall`）需要约 2 vCPU / 4GB 内存 / 10GB 磁盘；
  全部改用云端 ASR 时可以降到 1 vCPU / 2GB。
- 只需要放行 `8000/tcp`（WS）和 `8003/tcp`（OTA + 视觉），且**不要**对 `0.0.0.0/0`
  开放 —— 理由见 [`standalone-cloud-auth.md`](../my_explorations/docs/standalone-cloud-auth.md)。
