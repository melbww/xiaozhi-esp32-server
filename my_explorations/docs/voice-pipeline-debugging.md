# Voice Pipeline Debugging: What Actually Broke

Record of the standalone TTS/audio issues on `standalone-cloud` and the two
root causes, so the next person (or agent) does not repeat the same dead ends.

**Scope:** macOS `say` → `CustomTTS` → Opus → ESP32-S3 (Desk Bot 01).

---

## TL;DR

Two independent bugs produced one confusing symptom set ("English sounds
wrong, Chinese is silent"). Both were config, neither was audio code:

| # | Bug | Effect | Fix |
|---|---|---|---|
| 1 | `xiaozhi.audio_params.sample_rate` defaulted to **24000**, device is **16000** | Everything pitch/speed-shifted; Chinese degenerated to near-silence | Pin `16000` in `data/.config.yaml` |
| 2 | `CustomTTS.params` **deep-merge** inherited upstream `voice: zf_xiaoxiao` (a Mandarin voice) | English read by a Chinese voice; `response_format: mp3` vs `format: wav` mismatch | Override `voice: auto`, `response_format: wav` |

And one process trap that made both fixes look like they did nothing:

| # | Trap | Consequence |
|---|---|---|
| 3 | `CacheType.CONFIG` is `ttl=None`, manual invalidation only | **Config edits require a container restart.** Until then the old config keeps running. |

---

## Bug 1 — Sample rate mismatch

### Symptom
English intelligible but wrong pitch/timbre; Chinese essentially silent.

### Evidence
The device's own hello (from `docker logs`):

```json
"audio_params": {"format": "opus", "sample_rate": 16000, "channels": 1, "frame_duration": 60}
```

The server, however, logs what it decided to use:

```
[core.connection]-INFO-配置输出音频采样率为: 24000
```

### Root cause

`core/connection.py` reads the sample rate from **server config**, never from
the device's hello:

```python
self.sample_rate = self.welcome_msg["audio_params"]["sample_rate"]
```

And `main/xiaozhi-server/config.yaml` defaults to `24000`. That single value
drives both the Opus encoder and the `hello` the server sends back, so the
device was told "24 kHz" and fed 24 kHz while its codec was configured for
16 kHz.

### Fix

```yaml
xiaozhi:
  audio_params:
    format: opus
    sample_rate: 16000   # must match the device's hello
    channels: 1
    frame_duration: 60
```

**Rule:** the device is the authority on its audio format. If you change
firmware, re-read its `hello` before assuming 24 kHz.

---

## Bug 2 — `voice` param leaking through deep merge

### Symptom
Changing the English voice (`Zoe` → `Samantha`) produced **byte-identical**
audio. That was the tell — a different voice cannot sound the same.

### Root cause

`config/config_loader.py` merges `config.yaml` and `data/.config.yaml`
**recursively**, so nested blocks are combined, not replaced. Upstream
`config.yaml` ships Kokoro defaults inside `CustomTTS.params`:

```yaml
# main/xiaozhi-server/config.yaml (upstream)
CustomTTS:
  params:
    voice: "zf_xiaoxiao"        # Mandarin voice
    response_format: "mp3"
    return_download_link: true
```

Our override supplied only `input`, so the merged config still carried
`voice: zf_xiaoxiao`. The `say` service honours an explicit `voice`
(`pick_voice()` prefers it over language routing), so:

- English text → `zf_xiaoxiao` (a Chinese voice) → "weird tone, not like Zoe"
- `response_format: mp3` against `format: wav` → mismatch → silence

### Fix

```yaml
TTS:
  CustomTTS:
    type: custom
    url: http://<host>:8880/tts
    method: POST
    format: wav
    output_dir: tmp/
    params:
      input: "{prompt_text}"
      voice: "auto"                # let the say service route by language
      response_format: "wav"
      download_format: "wav"
      return_download_link: false
```

`local-say-tts.py` also treats `rate: 0`/`"auto"` as "choose by language"
rather than a literal rate.

### Inspect the MERGED config, not the file

This is the check that would have caught it immediately:

```python
import asyncio, json, sys; sys.path.insert(0, ".")
import config.config_loader as cl
print(json.dumps(asyncio.run(cl.load_config())["TTS"]["CustomTTS"], indent=2))
```

If you see `zf_xiaoxiao`, `mp3`, or `return_download_link: true`, the merge is
still leaking upstream defaults.

---

## Trap 3 — config cache has no TTL

`core/utils/cache/config.py`:

```python
CacheType.CONFIG: cls(strategy=CacheStrategy.FIXED_SIZE, ttl=None, max_size=20)  # 手动失效
```

`load_config()` returns the cached dict on every call after the first. There is
no expiry, so **editing `data/.config.yaml` does nothing until the process
restarts**.

```sh
my_explorations/standalone/standalone.sh restart   # always, after config edits
```

`{"type":"server","action":"update_config"}` over an existing WebSocket calls
`WebSocketServer.reload_config()` and rebuilds modules, but a plain restart is
less surprising.

---

## Verification method that actually reproduces the bug

Unit-testing each stage in isolation passes even when the real pipeline is
broken. Test with the **server's own code path**, and always check the
service-side log to see which voice was requested:

```python
from core.utils.tts import create_instance
tts = create_instance("custom", cfg["TTS"]["CustomTTS"], True)
data = asyncio.run(tts.text_to_speak("你好", None))   # must return RIFF bytes
```

Then confirm what the TTS service logged:

```sh
grep 'voice=' my_explorations/local-say-tts/local-say-tts.log | tail
# expect: voice=Zoe (Premium) rate=140 ... / voice=Yue (Premium) rate=180 ...
```

`voice=zf_xiaoxiao` there means the merge is still leaking Bug 2.

---

## Trap 4 — code edits are baked into the image

`Dockerfile-server` uses `COPY main/xiaozhi-server .`, and the compose file
bind-mounts only `data/`, `tmp/` and `models/`. So a Python edit is **not**
picked up by `standalone.sh restart` — it needs `standalone.sh up` (rebuild).

Symptom: you fix a bug, restart, and the old behaviour persists. Check the file
*inside* the container:

```sh
docker exec xiaozhi-esp32-server grep -n 'self.bitrate' \
  /opt/xiaozhi-esp32-server/core/utils/opus_encoder_utils.py
```

## Audio quality knobs (after the bugs are fixed)

| Knob | Default | Effect |
|---|---|---|
| `opus.bitrate` | `32000` (upstream `24000`) | Main fidelity lever. Measured SNR: 24k=21.3 dB, 32k=24.3 dB, 48k=29.0 dB, 64k=30.3 dB (48k→64k only +1.3 dB). 16 kHz caps frequency content at 8 kHz regardless, so bitrate buys accuracy, not bandwidth |
| `say -r` (rate) | EN `140`, ZH `180` | Speaking speed only, **not** quality |
| Voice choice | EN `Zoe (Premium)`, ZH `Yue (Premium)` | Timbre. All Apple voices cap at 22050 Hz |

## Current voice configuration

| Language | Voice | Rate |
|---|---|---|
| Chinese (`zh`) | `Yue (Premium)` | 180 |
| English | `Zoe (Premium)` | 140 |

Defaults live in `local-say-tts.py` (`VOICE_ZH`/`VOICE_EN`, `RATE_ZH`/`RATE_EN`);
override with env vars, or `SAY_TTS_VOICE` to force one voice for everything.

Installed alternatives worth trying on the device speaker: `Samantha`,
`Tingting`, `Meijia` (zh_TW), and the non-Premium voices generally sound
less "processed" on small speakers.

---

## Failure-mode cheat sheet

| Symptom | First thing to check |
|---|---|
| Voice change has no effect | Merged config (`voice` still leaking?) **and** was the container restarted? |
| All audio pitch-shifted / fast | `xiaozhi.audio_params.sample_rate` vs device `hello` |
| One language silent, other fine | Voice/parser mismatch; check the TTS service log for the actual `voice` |
| TTS log empty during conversation | Server not reaching the service (wrong `url`, or not restarted) |
| `docker exec` shows new config but behaviour unchanged | Config cache — restart the container |
