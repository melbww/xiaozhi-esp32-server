# 单机(standalone)云端部署的鉴权 (Auth Contexts)

> 基于 `main/xiaozhi-server/` 实际代码梳理。
> 结论先行:**没有单一开关能锁死后端**。`server.auth` 只保护 WebSocket,
> 而真正决定"只有我能连"的是网络暴露面。三层都要做。

## 前提:什么是 standalone

`config/config_loader.py:42-46` 决定运行模式:

```python
if custom_config.get("manager-api", {}).get("url"):
    config = await get_config_from_api_async(custom_config)   # → read_config_from_api = True
else:
    config = merge_configs(default_config, custom_config)     # → read_config_from_api 保持 False
```

- **standalone / 单模块部署** = `data/.config.yaml` 里**没有** `manager-api.url`。
- 没有智控台、MySQL、Redis;OTA 由 xiaozhi-server 自己提供
  (`core/http_server.py:45-64` 只有在 `read_config_from_api == False` 时才注册 `/xiaozhi/ota/`)。
- **代价**:没有设备绑定流程(`connection.py:818-821` 直接 `need_bind = False`),
  也就没有"设备身份"这一层。所以鉴权必须自己补齐。

## 三层防线概览

| 层 | 保护对象 | 是否强制 | 强度 |
|---|---|---|---|
| L1 `server.auth` + `auth_key` | 仅 WebSocket `:8000` | 建议必开 | 中(HMAC token) |
| L2 网络暴露面(安全组/隧道/反代) | **所有端口** | **必须** | **高(唯一真边界)** |
| L3 预算与风控(API key 限额、`max_output_size`) | 被滥用后的损失 | 建议 | 兜底 |

原因:L1 之所以不够,是因为 **OTA 接口本身无鉴权,却负责签发 token**(见下文 L2)。
公网裸暴露时,任何人 POST 一次 `/xiaozhi/ota/` 就能拿到一个有效 WS token,
L1 形同虚设。

---

## L1:内置 `server.auth`(WS 层 HMAC token)

### 校验逻辑

`core/websocket_server.py:210-231`:

```python
if self.auth_enable:                      # server.auth.enabled
    device_id = headers.get("device-id")
    client_id = headers.get("client-id")
    if self.allowed_devices and device_id in self.allowed_devices:
        return                            # ⚠ 白名单直接放行,完全不校验 token
    token = headers.get("authorization", "")
    if token.startswith("Bearer "):
        token = token[7:]
    else:
        raise AuthenticationError("Missing or invalid Authorization header")
    if not self.auth.verify_token(token, client_id=client_id, username=device_id):
        raise AuthenticationError("Invalid token")
```

### token 是什么

`core/auth.py:36-71`:

```python
token = f"{HMAC_SHA256(secret, f'{client_id}|{device_id}|{ts}')}.{ts}"
```

- 无明文身份信息,只有签名 + 时间戳。
- 默认有效期 **30 天**(`expire_seconds`,可用 `server.auth.expire_seconds` 覆盖)。
- **只由 OTA 接口签发**,随 OTA JSON 下发(`core/api/ota_handler.py:284-295`)。

### 推荐配置

```yaml
server:
  # ⚠ 必须显式设置,原因见下方陷阱 1
  auth_key: "把-这里-换成-32字节以上-随机hex"
  auth:
    enabled: true
    allowed_devices: []        # ⚠ 保持为空,原因见下方陷阱 2
    expire_seconds: 604800     # 可选,7 天;不写则 30 天
```

生成 `auth_key`:

```sh
openssl rand -hex 32
```

### 陷阱 1:`auth_key` 不设就每次重启都变

`app.py:54-63`:

```python
auth_key = config["server"].get("auth_key", "")
if not auth_key or len(auth_key) == 0 or "你" in auth_key:
    auth_key = config.get("manager-api", {}).get("secret", "")
    if not auth_key or len(auth_key) == 0 or "你" in auth_key:
        auth_key = str(uuid.uuid4().hex)      # 每次启动随机生成
config["server"]["auth_key"] = auth_key
```

standalone 没有 `manager-api.secret`,所以留空 → 每次启动都是新随机值 →
**所有已签发 token 立即失效**,设备重连静默失败,直到重新 OTA。

**必须**:显式写入固定值,并纳入备份(它等同于签名私钥)。

### 陷阱 2:`allowed_devices` 是"免检通道",不是"额外校验"

`websocket_server.py:216-218` 在 token 校验**之前**直接 `return`。
并且 `ota_handler.py:286-290` 逻辑是反的——白名单非空时,**列表内设备反而不签发 token**:

```python
if self.auth_enable:
    if self.allowed_devices:
        if device_id not in self.allowed_devices:   # 只有不在白名单的才发 token
            token = self.auth.generate_token(client_id, device_id)
    else:
        token = self.auth.generate_token(client_id, device_id)
```

也就是说:白名单条目 = "谁伪造这个 MAC header 都能免凭证进来"。
而 `Device-Id` 是明文 header,伪造零成本(`websocket_server.py:87` 还支持从 URL query 读取)。

**公网部署必须保持 `allowed_devices: []`**。它只适合内网便利场景,不是安全控制。

### 陷阱 3:auth 关闭时,连 identity 都不校验

`auth.enabled: false` 时 `_handle_auth` 整个跳过。standalone 又没有
`need_bind` 流程,所以任何能到达 `:8000` 并带任意 `Device-Id` 的客户端
都能直接对话,消耗你的 LLM 额度。

---

## L2:网络暴露面(真正的边界)

### 关键事实:OTA 接口无鉴权,却签发 token

standalone 下 `:8003` 暴露以下路由(`core/http_server.py:45-64`):

| 端口 | 端点 | 保护情况 |
|---|---|---|
| 8003 | `GET/POST /xiaozhi/ota/` | **无鉴权** — 匿名请求即可拿到新 token |
| 8003 | `GET /xiaozhi/ota/download/{filename}` | **无鉴权** — 固件下载 |
| 8003 | `GET/POST /mcp/vision/explain` | Bearer token,**但 `Client-Id: web_test_client` 可完全跳过** |
| 8000 | `/xiaozhi/v1/` (WS) | `server.auth`(L1) |

`core/api/vision_handler.py:33-45`:

```python
client_id = request.headers.get("Client-Id", "")
if client_id == "web_test_client":          # ⚠ 硬编码调试后门
    return True, device_id
if not auth_header.startswith("Bearer "):
    return False, None
```

**推论**:公网上,**视 `/xiaozhi/ota/` 和 `/mcp/vision/explain` 为未鉴权**,
L1 的 token 机制只有在 L2 收窄了 OTA 可达性之后才有意义。

### 按可靠性排序的做法

1. **安全组只放行自己的公网 IP(最推荐,家宽 IP 固定时)**
   Alicloud 安全组:`8000/tcp`、`8003/tcp` 的源地址填自己家/公司出口 IP,
   不要 `0.0.0.0/0`。零成本,强度最高。

2. **WireGuard / Tailscale 隧道,完全不发布端口**
   家宽 IP 动态、或不想维护 ACL 时用这个。设备/客户端只走**出站**即可。
   端口只绑私网网卡。

3. **反代 + TLS + 速率限制**
   必须公网暴露时:Caddy/nginx 终止 TLS,`server.ip` 绑私网/回环,
   对 `/xiaozhi/ota/` 加 `limit_req`(抑制 token 批量获取):
   ```nginx
   limit_req_zone $binary_remote_addr zone=ota:10m rate=5r/m;
   location /xiaozhi/ota/ { limit_req zone=ota burst=3 nodelay; proxy_pass http://127.0.0.1:8003; }
   ```
   同时把 `/mcp/vision/explain` 也纳入同一 ACL —— 它有调试后门,等同于未鉴权。

4. **别把 `0.0.0.0` 留给敏感端口**:standalone 只有 `:8000` 和 `:8003`
   需要可达;机器上若同时放了别的东西(数据库、监控),安全组不能顺手全开。

### 别忘 `websocket` / `vision_explain` 下发地址

`core/http_server.py:30-33` 在配置里出现 `你` 时回退到 `ws://{local_ip}`。
云主机 `get_local_ip()` 返回**私网地址**(如 `172.x`),设备连不上。必须显式写公网地址:

```yaml
server:
  ip: 0.0.0.0
  port: 8000
  http_port: 8003
  websocket: ws://<公网IP或域名>:8000/xiaozhi/v1/
  vision_explain: http://<公网IP或域名>:8003/mcp/vision/explain
```

走 TLS 反代时改 `wss://` / `https://`,并确认设备固件支持。

---

## L3:风控与止损(假设 token 已泄露)

- **专用 API key + 供应商侧额度上限**(LLM / ASR / TTS 各一套,不要复用主账号 key)。
- `max_output_size`:设备级每日输出字数上限,standalone 也可用
  (`connection.py:929-930` 设置,`receiveAudioHandle.py:94-99` 拦截)。
- `close_connection_no_voice_time: 120`(默认已开):空闲连接自动回收。
- **定期轮换 `auth_key`**:因为现在是静态配置,轮换成本低;轮换后所有旧 token 失效,
  设备下次 OTA 自动换新。
- `data/.memory.yaml` 是明文记忆,别放进任何会被 web 服务的目录
  (standalone 模式下 `save_to_file=True` 会写它,见 `mem_local_short.py:126-133`)。

---

## 快速检查清单

```yaml
# data/.config.yaml
server:
  auth_key: "<openssl rand -hex 32>"   # 必须显式固定
  auth:
    enabled: true
    allowed_devices: []                # 必须为空
```

- [ ] 没有 `manager-api.url`(确认是 standalone)
- [ ] `auth_key` 已固定并备份,重启后不变
- [ ] `auth.enabled: true`,`allowed_devices` 为空
- [ ] 安全组/隧道:8000、8003 不对 `0.0.0.0/0` 开放
- [ ] `websocket` / `vision_explain` 指向公网可达地址,不是私网 IP
- [ ] 视 `/xiaozhi/ota/` 与 `/mcp/vision/explain` 为未鉴权,已限速或仅内网可达
- [ ] LLM/ASR/TTS 使用专用 key 并设置额度上限
- [ ] `auth_key` 有轮换计划

## 相关代码位置

| 主题 | 位置 |
|---|---|
| 模式判定 | `config/config_loader.py:42-46` |
| `auth_key` 回退逻辑 | `app.py:51-63` |
| WS 鉴权 | `core/websocket_server.py:63-69`, `210-231` |
| token 生成/校验 | `core/auth.py:22-71` |
| token 签发(OTA 下发) | `core/api/ota_handler.py:284-295` |
| OTA 路由注册(仅 standalone) | `core/http_server.py:45-64` |
| 视觉接口鉴权 + 调试后门 | `core/api/vision_handler.py:20-45` |
| standalone 跳过设备绑定 | `core/connection.py:818-821` |
| 输出字数限制 | `core/connection.py:929-930`, `core/handle/receiveAudioHandle.py:94-99` |
