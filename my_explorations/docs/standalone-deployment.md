# Standalone Cloud Deployment

How to run **only** `xiaozhi-server` on a cloud box and point your own bot at it.
This is the trimmed branch — there is no console, database or simulator to set up.

Related reading:

- [standalone-cloud-auth.md](./standalone-cloud-auth.md) — why "only I can connect"
  depends on the network edge, not on `server.auth` alone. **Read before exposing ports.**
- [memory-providers-standalone.md](./memory-providers-standalone.md) — which
  `selected_module.Memory` to pick and what data leaves the box.
- [../standalone/README.md](../standalone/README.md) — the `standalone.sh` wrapper.

## 1. What actually runs

```text
ESP32 device
  │  OTA    → http(s)://<host>:8003/xiaozhi/ota/      (issues the WS token)
  │  WS     → ws(s)://<host>:8000/xiaozhi/v1/         (audio in, audio out)
  │  Vision → http(s)://<host>:8003/mcp/vision/explain (camera photos)
  ▼
xiaozhi-server  (the only process)
  ├─ VAD     local   models/snakers4_silero-vad
  ├─ ASR     local   models/SenseVoiceSmall        (or a cloud ASR provider)
  ├─ LLM     remote  any OpenAI-compatible endpoint
  ├─ TTS     remote  EdgeTTS / Doubao / ...
  ├─ Memory  local   data/.memory.yaml (mem_local_short) or sqlite (powermem)
  └─ Logs    tmp/server.log  ← log-viewer reads this
```

Two ports, one container, two volume-backed directories (`data/`, `models/`).
No MySQL, no Redis, no `:8002`.

## 2. Prepare the box

Minimum for the **local** ASR path (what `config.yaml` ships with):

| Resource | Why |
|---|---|
| 2 vCPU | SenseVoiceSmall + Silero run on CPU |
| 4 GB RAM | FunASR/torch peaks ~2.5 GB while transcribing |
| 10 GB disk | ~900 MB models + audio temp files + logs |

Swap cloud ASR (Aliyun / Doubao / Tencent — `type: *.stream`) if you want a
1 vCPU / 2 GB box; then neither model needs to be downloaded.

## 3. Configure

```sh
cp my_explorations/standalone/config.example.yaml main/xiaozhi-server/data/.config.yaml
```

Edit `data/.config.yaml`; the only fields that *must* be right:

```yaml
server:
  websocket: ws://<public ip or domain>:8000/xiaozhi/v1/     # not the private 172.x
  vision_explain: http://<public ip or domain>:8003/mcp/vision/explain
  auth_key: "<openssl rand -hex 32>"                          # fixed, backed up
  auth:
    enabled: true
    allowed_devices: []        # MUST stay empty (see auth doc, pitfall 2)
```

Check it parses and every `selected_module` entry exists:

```sh
my_explorations/standalone/standalone.sh check
```

## 4. Run

```sh
my_explorations/standalone/standalone.sh up      # docker compose up -d --build
my_explorations/standalone/standalone.sh logs
```

First boot builds the image from `Dockerfile-server` (~5–10 min, downloads
torch). Subsequent starts reuse it.

Non-Docker alternative (same config semantics):

```sh
cd main/xiaozhi-server
pip install -r requirements.txt
python app.py          # needs data/.config.yaml, models/ in place, ffmpeg installed
```

## 5. Point the device at it

1. Set the device's OTA address to `http://<host>:8003/xiaozhi/ota/`.
2. Reboot it. `GET /xiaozhi/ota/` returns the `websocket` URL and a token.
3. The device opens `ws://<host>:8000/xiaozhi/v1/` with `Authorization: Bearer <token>`.

Firmware OTA files go in `main/xiaozhi-server/data/bin/<model>_<version>.bin`
(served at `/xiaozhi/ota/download/{filename}`).

Verify by hand:

```sh
curl -s http://<host>:8003/xiaozhi/ota/ -H 'Device-Id: aa:bb:cc:dd:ee:ff' \
  -H 'Client-Id: 0000-1111' | python3 -m json.tool
```

## 6. Expose it safely

Do **not** put `8000/tcp` and `8003/tcp` behind `0.0.0.0/0`. `/xiaozhi/ota/` is
unauthenticated and hands out tokens, so it *is* the real perimeter:

- Security group restricted to your own egress IP (best, free), or
- WireGuard/Tailscale tunnel with ports bound to the private interface, or
- Caddy/nginx TLS termination + `limit_req` on `/xiaozhi/ota/`.

Full reasoning and the nginx snippet: [standalone-cloud-auth.md](./standalone-cloud-auth.md).

Then budget-guard the keys: separate LLM/ASR/TTS keys with provider-side spend
caps. The daily per-device output cap (`max_output_size`) is set **per agent**
in the console's private config, so in standalone it is effectively unset
(`connection.py` initialises it to `0` = unlimited) — provider-side quotas are
your only backstop here.

## 7. Operate it

```sh
my_explorations/log-viewer/log-viewer.sh start    # http://127.0.0.1:8007/logs.html
```

The panel tails `docker logs xiaozhi-esp32-server` **and** `tmp/server.log`,
groups lines by `session_id`, and filters VAD / ASR / LLM / TTS / tool stages —
that is how you see what the bot heard, thought and said.

Every tool call is recorded in `server.log` (`工具调用:` / `工具结果:`), which is
the standalone replacement for the console's chat history.

**Which command after which edit** — getting this wrong makes fixes appear to
do nothing, because both of these silently keep running the old code:

| You changed | Run | Why |
|---|---|---|
| `data/.config.yaml` | `standalone.sh restart` | Config is cached with `ttl=None`, and read once per process |
| Python under `main/xiaozhi-server/` | `standalone.sh up` | `Dockerfile-server` COPYs the source; only `data/`, `tmp/`, `models/` are bind-mounted |

Confirm what is actually running before debugging further:

```sh
docker exec xiaozhi-esp32-server grep -n 'self.bitrate' \
  /opt/xiaozhi-esp32-server/core/utils/opus_encoder_utils.py
```

Config changes: edit `data/.config.yaml`, then **always**
`standalone.sh restart` (~20 s). The process caches the merged config with
`ttl=None` (`core/utils/cache/config.py`, `CacheType.CONFIG`), so edits have
**no effect until the container restarts** — this is the single most confusing
failure mode in this setup. Verify with:

```sh
docker exec xiaozhi-esp32-server sed -n '/CustomTTS:/,/^Memory:/p' \
  /opt/xiaozhi-esp32-server/data/.config.yaml
```

Also remember `config.yaml` + `data/.config.yaml` are **deep-merged**: nested
blocks such as `CustomTTS.params` inherit upstream defaults unless you override
each key. See [voice-pipeline-debugging.md](./voice-pipeline-debugging.md).

Backup: `data/` holds `auth_key`, `.memory.yaml` and `bin/`. Losing `auth_key`
just forces every device through OTA again; losing `.memory.yaml` loses memory.

## 8. Gotchas that cost the most time

| Symptom | Cause |
|---|---|
| Device connects, then silently fails on every reboot | `auth_key` unset → new random key each start (auth doc, pitfall 1) |
| Device never reaches the server | `server.websocket` left at the example value, so the server advertises the private IP |
| Torch complains about `transformers` | `transformers>=5` needs torch>=2.6; requirements pins `<5` |
| Memory resets | `mem_local_short` writes `data/.memory.yaml` — make `data/` a persistent volume |
| `powermem` query errors after changing embedder | vector dims mismatch; clear the sqlite table or set `embedding_dims` |
| `ffmpeg` missing | `check_ffmpeg_installed()` blocks startup; the Docker image already has it |
