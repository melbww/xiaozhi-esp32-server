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
| Needs embedding | no (server-side) |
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
# mem0/memory/main.py:488
def __init__(self, config: MemoryConfig = MemoryConfig()):
    self.embedding_model = EmbedderFactory.create(config.embedder.provider, ...)
    self.vector_store    = VectorStoreFactory.create(config.vector_store.provider, ...)
    self.llm             = LlmFactory.create(config.llm.provider, ...)
    self.db              = SQLiteManager(config.history_db_path)
```

No HTTP at all — local vector store + local history DB + your choice of LLM and
embedder. Fully self-hosted, no extra container.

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

**Route A (no extra container, bigger rewrite):** `Memory(config=MemoryConfig(...))`
requires building a `MemoryConfig` object from the flat config dict rather than
passing `api_key`; the provider's `save_memory`/`query_memory` call shapes
(`client.add(messages, user_id=...)`, `client.search(q, filters=...)`) already
match `.add`/`.search`, so the call sites mostly survive.

## 6. Decision table

| Option | Self-hosted | Data leaves box | Code change | Extra container |
|---|---|---|---|---|
| `mem_local_short` | n/a (local) | no | none | none |
| `mem0ai` (current) | no — SaaS | **yes** | none | none |
| mem0 OSS `Memory` | yes, embedded | no | yes, provider rewrite | none |
| mem0 server + `host` | yes | no | yes, ~3 lines + `/v1/ping/` | yes |
| **`powermem` + sqlite** | **yes** | **no** | **none** | **none** |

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
