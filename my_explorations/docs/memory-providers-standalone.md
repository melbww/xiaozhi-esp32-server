# Memory Providers in Standalone Deployment (mem0ai / powermem / mem_local_short)

> Verified against `main/xiaozhi-server/` source and the actual pinned wheel
> `mem0ai==2.2.1` (`requirements.txt:27`).
> Conclusion first: **all three work in standalone**, but only `powermem` is
> self-hosted with zero code changes. `mem0ai` requires a patch to leave Mem0's cloud.

## 1. The standalone/API split does not apply to mem0ai or powermem

`mem_local_short` is the only provider that cares about deployment mode. It defines:

```python
# core/providers/memory/mem_local_short/mem_local_short.py:135-196
async def save_memory(self, msgs, session_id=None):
    ...
    if self.save_to_file:
        result = self.llm.response_no_stream(short_term_memory_prompt, msgStr, ...)
        self.short_memory = json_str
        self.save_memory_to_file()          # -> data/.memory.yaml
    else:
        await generate_and_save_chat_summary(summary_id)   # -> manager-api
```

`connection.py:979-984` supplies the flag:

```python
self.memory.init_memory(
    role_id=self.device_id,
    llm=self.llm,
    summary_memory=self.config.get("summaryMemory", None),
    save_to_file=not self.read_config_from_api,   # standalone => True
)
```

For `mem0ai` and `powermem` this is a **no-op argument**, because the base class
swallows it:

```python
# core/providers/memory/base.py:26
def init_memory(self, role_id, llm, **kwargs):   # save_to_file lands in **kwargs and is dropped
    self.role_id = role_id
    self.llm = llm
```

Neither provider has a `save_to_file` branch. In standalone **and** in
Manager-API mode they behave identically. What actually matters is **what
external dependency each one carries**.

## 2. Per-provider dependency reality

### `mem_local_short`

| | |
|---|---|
| External service | none |
| Needs LLM | yes (summarizer) |
| Needs embedding | no |
| Data location | `data/.memory.yaml` (standalone) / agent `summaryMemory` (API) |
| Retrieval | none — whole summary replayed into `<memory>` every turn |
| Per-turn API calls | 0 |

Cheapest option. In standalone it summarizes **user + assistant** turns; the
Manager-API path is user-turns-only (see `standalone-cloud-auth.md` sibling notes
and `AgentChatSummaryServiceImpl.java:278-292`).

### `mem0ai`

```python
# core/providers/memory/mem0ai/mem0ai.py:26
self.client = MemoryClient(api_key=self.api_key)
```

| | |
|---|---|
| External service | **Mem0 cloud (SaaS)** — `api.mem0.ai` |
| Needs LLM | no (server-side) |
| Needs embedding | no (server-side) — **only because Mem0 runs them for you** |
| Data location | **Mem0 cloud** |
| Retrieval | real semantic search per turn (`client.search`, lines 90-92) |
| Per-turn API calls | 1 |

Runs fine standalone, but **"self-hosting the backend" does not make this
local** — conversations leave your infrastructure. Free tier is 1000 calls/month
(`config.yaml:296-297`), and `query_memory` fires on every LLM turn
(`connection.py:1131-1135`), so a voice session burns quota quickly.

### `powermem`

```python
# core/providers/memory/powermem/powermem.py:124-131
from powermem import UserMemory      # enable_user_profile: true
# or
from powermem import AsyncMemory     # enable_user_profile: false
self.memory_client = AsyncMemory(config=powermem_config)
```

| | |
|---|---|
| External service | **none** (embedded SDK, no daemon) |
| Needs LLM | **yes** |
| Needs embedding | **yes** |
| Data location | yours — default SQLite (`config.yaml:334-336`) |
| Retrieval | semantic search |
| Per-turn API calls | 1 |

The only genuinely self-contained option out of the box. Shipped default is
local SQLite:

```yaml
vector_store:
  provider: sqlite
  config: {}
```

Note the SDK defaults are `llm_provider: qwen` / `embedding_provider: qwen`
pointing at DashScope (`config.yaml:311-333`), so "free" only holds if you
either use a free-tier model or point `openai_base_url` at a local server
(Ollama, llama.cpp). If you switch embedding models you must match
`embedding_dims` (e.g. 1024) to the SQLite collection, or clear the existing
table — a dimension mismatch fails at query time.

## 3. Can mem0ai be self-hosted?

**Yes.** The pinned wheel exports two classes (`mem0/__init__.py` of
`mem0ai==2.2.1`):

```python
from mem0.client.main import AsyncMemoryClient, MemoryClient
from mem0.memory.main import AsyncMemory, Memory
```

So there are two routes.

### Route A — OSS embedded: `mem0.Memory`

```python
# mem0/memory/main.py:488-500
def __init__(self, config: MemoryConfig = MemoryConfig()):
    self.embedding_model = EmbedderFactory.create(config.embedder.provider, ...)
    self.vector_store    = VectorStoreFactory.create(config.vector_store.provider, ...)
    self.llm             = LlmFactory.create(config.llm.provider, ...)
    self.db              = SQLiteManager(config.history_db_path)
```

No HTTP to Mem0 — local vector store + local history DB + your choice of LLM and
embedder. Fully self-hosted, no extra container.

> **The `...` above is not optional plumbing.** The defaults do *not* run on a
> bare box: `EmbedderConfig.provider` defaults to `"openai"`
> (`mem0/embeddings/configs.py:7-10`) and `VectorStoreConfig.provider` defaults
> to `"qdrant"` (`mem0/vector_stores/configs.py:7-10`). `Memory(MemoryConfig())`
> therefore tries to reach OpenAI's embedding API **and** a Qdrant server, and
> fails at init on a clean VM. You must choose both explicitly.

**Runnable local config (no external service at all):**

```python
from mem0 import Memory
from mem0.configs.base import MemoryConfig

config = MemoryConfig(
    # 1) Extractor LLM — swap for your provider; `vllm`/`ollama` for fully local
    llm={
        "provider": "openai",
        "config": {
            "model": "qwen-plus",
            "openai_base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "api_key": "<key>",
        },
    },
    # 2) Embedder — fastembed runs in-process on ONNX, no API call
    embedder={
        "provider": "fastembed",
        "config": {"model": "thenlper/gte-large"},   # dims auto-detected (1024)
    },
    # 3) Vector store — chroma on local disk
    vector_store={
        "provider": "chroma",
        "config": {"collection_name": "mem0", "path": "/data/chroma"},
    },
    history_db_path="/data/mem0/history.db",
)
memory = Memory(config)
```

Notes verified from the wheel:

- `fastembed` sets `embedding_dims` automatically from the model
  (`mem0/embeddings/fastembed.py:18-19`) — so no manual dims needed here,
  unlike powermem's SQLite path.
- `chroma` **requires** either `path` or `host`+`port`, otherwise it raises
  `ValueError` at config construction (`mem0/configs/vector_stores/chroma.py`
  `check_connection_config`). `path: /tmp/chroma` is the internal default only
  when the cloud branch is taken.
- `chroma` also rejects unknown keys ("Extra fields not allowed"), so do not
  paste powermem's `embedding_model_dims` into it.
- Alternative local store: `faiss` (`path`, `embedding_model_dims`, default
  1536 — must match your embedder).
- Supported embedders (`mem0/embeddings/configs.py:13-24`): `openai`, `ollama`,
  `huggingface`, `azure_openai`, `gemini`, `vertexai`, `together`, `lmstudio`,
  `langchain`, `aws_bedrock`, `fastembed`.
- Supported LLMs (`mem0/llms/configs.py:10-29`) include `ollama`, `vllm`,
  `lmstudio`, `deepseek`, `openai` — use one of these for a local extractor.

**Cost shape:** `save_memory` embeds every extracted fact; `query_memory`
embeds the query. One LLM call + one embed call per turn, minimum.

### Route B — self-hosted server: `MemoryClient(host=...)`

```python
# mem0/client/main.py:222-227
def __init__(self, api_key=None, host=None, client=None):
    self.host = host or "https://api.mem0.ai"
```

mem0 ships a Docker image exposing the same REST API, so pointing `host` at it
works without changing call sites.

## 4. But this repo cannot use either route as-is

Two hard blockers in `core/providers/memory/mem0ai/mem0ai.py`:

**Blocker 1 — `host` is never read.**
Line 26 calls `MemoryClient(api_key=self.api_key)` with no `host`. The provider
only reads `api_key` and `api_version` (`__init__`, lines 13-23). So `mem0ai`
mode **always** targets `api.mem0.ai` regardless of `config.yaml`. Self-hosting
is a **code change**, not a config change.

**Blocker 2 — construction pings Mem0 and raises on a bad shape.**

```python
# mem0/client/main.py:266, 279-292
self.user_email = self._validate_api_key()
...
response = self.client.get("/v1/ping/", params=params)
response.raise_for_status()
data = response.json()
if data.get("org_id") and data.get("project_id"):
    self.org_id = data.get("org_id")
    self.project_id = data.get("project_id")
```

Any self-hosted server must answer `GET /v1/ping/` with `org_id`/`project_id`,
or the client raises `ValueError` at init and `use_mem0` becomes `False`
(lines 28-31) — memory silently degrades to empty results, not a loud failure.

Also note `setup_config()` is called at import time and `capture_client_event`
telemetry runs on init — even a self-hosted deployment has that code path in
play. Check `MEM0_TELEMETRY` if you care.

## 5. Minimum patches (sketches — not applied to the repo)

**Route B (smaller diff, needs a mem0 server container):**

```python
# core/providers/memory/mem0ai/mem0ai.py
self.api_key = config.get("api_key", "")
self.host    = config.get("host", "") or None        # add
...
self.client = MemoryClient(api_key=self.api_key, host=self.host)
```

```yaml
Memory:
  mem0ai:
    type: mem0ai
    api_key: <any non-empty string the server accepts>
    host: http://mem0-server:8888
```

**Route A (no extra container, bigger rewrite).** `Memory` takes a
`MemoryConfig` object, not the flat dict this provider reads, so the config
mapping must be built explicitly. The provider's call sites mostly survive
because `Memory.add(messages, user_id=...)` / `Memory.search(q, filters=...)`
match the `MemoryClient` shapes used today.

```python
# core/providers/memory/mem0ai/mem0ai.py — conceptual
from mem0 import Memory
from mem0.configs.base import MemoryConfig

self.use_mem0 = True
self.client = Memory(
    MemoryConfig(
        llm={"provider": cfg.get("llm_provider", "openai"), "config": {...}},
        embedder={
            "provider": cfg.get("embedding_provider", "fastembed"),
            "config": {"model": cfg.get("embedding_model", "thenlper/gte-large")},
        },
        vector_store={
            "provider": cfg.get("database_provider", "chroma"),
            "config": {
                "collection_name": "mem0",
                "path": cfg.get("database_path", "/data/chroma"),
            },
        },
        history_db_path=cfg.get("history_db_path", "/data/mem0/history.db"),
    )
)
```

Gotchas that make this a *rewrite* rather than a rename:

- `Memory` exposes `add`/`search` as **sync**; the provider wraps them in
  `asyncio.to_thread` already (`mem0ai.py:63-65, 90-92`), so that part is fine.
- `Memory.search` returns the **same shape** as `MemoryClient.search` —
  `{"results": [{...}]}` (`mem0/memory/main.py:1439-1440` and its
  `return {"results": original_memories}`), so `query_memory`'s existing parser
  in `mem0ai.py:93-118` works unchanged. (I initially assumed the OSS client
  returned a bare list; that is not the case in 2.2.1.)
- Init no longer raises on a missing API key, so failure is quieter than the
  SaaS path; log explicitly if `Memory(...)` throws.


## 6. Decision table

| Option | Self-hosted | Data leaves box | Needs embedding API | Default works standalone | Code change | Extra container |
|---|---|---|---|---|---|---|
| `mem_local_short` | n/a (local) | no | no | yes | none | none |
| `mem0ai` (current) | no — SaaS | **yes** | no (server-side) | yes | none | none |
| mem0 OSS `Memory` | yes, embedded | no (if `fastembed`) | yes, unless `fastembed`/`ollama` | **no** (openai + qdrant) | yes, provider rewrite | none |
| mem0 server + `host` | yes | no | no (server-side) | no | yes, ~3 lines + `/v1/ping/` | yes |
| **`powermem` + sqlite** | **yes** | **no** | yes, unless pointed at Ollama | **yes** (sqlite) | **none** | **none** |

The two embedded options (mem0 OSS `Memory`, powermem) are the **same
architecture**: LLM extractor + embedder + vector store + local history.
They differ mainly in their *defaults* — powermem ships SQLite-ready, mem0 ships
OpenAI-embeddings + Qdrant, so mem0 needs more explicit wiring to run locally.
Both call an embedding provider unless you choose a local embedder
(`fastembed`/`ollama`).

## 7. Recommendation for a standalone cloud box

- **Privacy is the goal** → `powermem` with `sqlite`. Already embedded, config
  exposed, `save_memory`/`query_memory` unchanged between modes. Put the SQLite
  file on a persistent volume. Point LLM/embedder at a local server for a fully
  offline setup, and match `embedding_dims`.
- **You already run a mem0 server, or want mem0's extraction quality** → Route B
  (`host` param). Smallest patch, but verify its `/v1/ping/` response shape.
- **Zero infra, data may leave** → `mem0ai` as shipped, but budget for the
  1000-call monthly cap against per-turn queries.
- **Max privacy, no embeddings, short conversations** → `mem_local_short`; and in
  standalone it even keeps assistant replies.

Self-hosting mem0 is strictly more work than `powermem` for roughly the same
outcome. Choose it for quality/consistency reasons, not for self-hosting alone.

**If you do want mem0 locally, Route A is the better choice** despite the bigger
diff: `fastembed` (in-process ONNX) + `chroma` on a volume gives you a
memory stack with no external service at all, and avoids running a second
container just to host code you already have as a library.

## 8. Code locations

| Topic | Location |
|---|---|
| Mode switch (standalone vs API) | `config/config_loader.py:42-46` |
| `save_to_file` passed in | `core/connection.py:979-984` |
| `save_to_file` swallowed by base | `core/providers/memory/base.py:26` |
| `mem_local_short` fork | `core/providers/memory/mem_local_short/mem_local_short.py:135-198` |
| `mem0ai` client construction (no `host`) | `core/providers/memory/mem0ai/mem0ai.py:26` |
| `mem0ai` per-turn search | `core/providers/memory/mem0ai/mem0ai.py:72-118` |
| per-turn `query_memory` call site | `core/connection.py:1129-1135` |
| `powermem` init / factory | `core/providers/memory/powermem/powermem.py:40-148` |
| `powermem` save | `core/providers/memory/powermem/powermem.py:150-216` |
| Provider config blocks | `main/xiaozhi-server/config.yaml:293-350` |
| Pinned deps | `main/xiaozhi-server/requirements.txt:27-28` |
| mem0 SDK exports | `mem0/__init__.py` (wheel `mem0ai==2.2.1`) |
| mem0 `MemoryClient.__init__` | `mem0/client/main.py:222-266` |
| mem0 `_validate_api_key` | `mem0/client/main.py:279-292` |
| mem0 OSS `Memory.__init__` | `mem0/memory/main.py:488-516` |
| mem0 default embedder (`openai`) | `mem0/embeddings/configs.py:7-10` |
| mem0 default vector store (`qdrant`) | `mem0/vector_stores/configs.py:7-10` |
| mem0 `fastembed` auto-dims | `mem0/embeddings/fastembed.py:15-19` |
| mem0 chroma config validation | `mem0/configs/vector_stores/chroma.py` |
| mem0 `Memory.search` return shape | `mem0/memory/main.py:1439-1440` |
