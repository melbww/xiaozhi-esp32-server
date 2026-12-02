framework for memory management for companion chat bot
November 10, 2026
A memory management framework for an AI companion chatbot requires a multi-tiered architecture that balances emotional continuity, personal details, relationship progression, and token efficiency.

Tiered Memory Architecture

Companion chatbots require more than standard task-oriented RAG (Retrieval-Augmented Generation); they need a balance of immediate context, long-term episodic facts, emotional state, and narrative history.

Memory Tier	What it Stores	Typical Mechanism	Lifespan
Working / Sensory Memory	Current turn, immediate tone, micro-expressions, or typing cues	Raw message buffer (pending_text)	Seconds to minutes
Short-Term (Session) Memory	Ongoing conversation flow, current topic, immediate mood	Sliding window buffer (ConversationBufferMemory)	Active session / hours
Long-Term Episodic Memory	Specific past events, shared milestones, dates, jokes	Vector database (e.g., Qdrant, Pinecone, Weaviate)	Weeks, months, or years
Long-Term Semantic/Persona Memory	User preferences, core traits, relationship status, backstory	Graph database or structured user profile (e.g., Mem0, Zep)	Permanent / persistent
Summarized / Compressed Memory	Condensation of older chat logs	Recursive/hierarchical LLM or BART/T5 summaries	Archival


Core Components of the Framework


1. Ingestion & Extraction Pipeline

• Dual-Write Pattern: As the user and companion exchange messages, incoming text is written simultaneously to the raw short-term buffer and queued for an async extraction worker.
• Entity & Fact Extraction: An extraction LLM or specialized extractor parses the turn to pull out key-value pairs (e.g., user_pet_name: "Buster", user_job: "graphic designer", user_feeling: "anxious about interview on Thursday").
• Deduplication & Conflict Resolution: If a new fact contradicts an old one (e.g., "I quit my job"), the system updates or deprecates the old memory node rather than duplicating it.

2. Retrieval & Context Injection (The Prompt Builder)

When a new user message arrives, the orchestrator assembles the LLM prompt using a tiered injection strategy:
• System Prompt + Persona Sheet: Core rules, boundaries, and emotional tone.
• Dynamic User Profile / Semantic Facts: Top N most relevant facts retrieved via vector/graph search (e.g., using Mem0 or Letta/MemGPT).
• Condensed Long-Term Summary: A rolling summary of older conversations to maintain narrative arc.
• Recent Sliding Buffer: The last K raw messages (pending_text) for immediate conversational cadence.

3. Lifecycle & Forgetting Mechanisms (Garbage Collection)

Companions feel robotic if they remember everything or recall trivial lines from 6 months ago out of context.
• Importance Scoring: Tag memories with a weight based on emotional resonance, user emphasis, or recurrence.
• Time-to-Live (TTL) & Decay: Lower-importance session chatter fades away, while high-weight milestone memories persist indefinitely.
• Hierarchical Summarization: When the short-term buffer exceeds token limits, a summarization pass condenses the block into the long-term summary log and flushes the raw buffer.

Established Open-Source Frameworks to Build On

Instead of writing a memory layer from scratch, production companion projects leverage specialized memory and agent frameworks:
• Mem0: Specialized in adaptive, persistent user memory with easy API hooks for adding, updating, and searching long-term user facts.
• Letta (formerly MemGPT): Designed around OS-inspired tiered memory architectures (core memory vs. archival memory) with self-editing memory capabilities.
• Zep: Uses a hybrid vector + graph approach suited for long-running agent and companion sessions.
• LangChain / LlamaIndex Memory Modules: Modular abstractions (ConversationSummaryMemory, custom vector stores) for rapid prototyping.
Are you building this using a specific orchestration stack (like LangChain, LlamaIndex, or custom Python/Node) or targeting a specific LLM backend (local models via Ollama vs. proprietary APIs)?
• 
Mem0
How to Build a Customer Service Chatbot with Persistent ...
Core architecture for a memory-aware customer chatbot For production systems, memory-aware chatbots typically follow a layered des...
• 
Hugging Face
README.md · MYAIGF/memory-driven-ai
Model description Designed to interface seamlessly with leading LLM providers such as OpenAI, Anthropic, and Claude, this chatbot ...
• 
Medium·Amirmahdi aboutalebi
Building a Memory-Efficient RAG Chatbot: New Long-Short-Term Memory Approach | by Amirmahdi aboutalebi | Medium
Architecture: Hybrid long-short-term memory for RAG chatbots combining short-term `pending_text` for recent messages and long-term...
Show all
are there any active and open github repo for this?
November 10, 2026
Yes, there are several highly active, open-source GitHub repositories specifically built for AI agent and companion memory frameworks, ranging from production-ready infra layers to local-first, niche companion architectures:

1. General & Production-Ready Memory Infrastructures

These projects handle the heavy lifting of extraction, graph relationships, and vector search, allowing you to plug them directly into your chatbot application.
• mem0ai / mem0 (The Memory Layer for AI Agents)
	• What it is: A drop-in infrastructure for long-term memory.
	• Why it's great for companions: It uses a single-pass hierarchical distillation system. It automatically captures user preferences, adapts over time, and enforces cross-session consistency so your chatbot remembers persistent user facts.
• letta-ai / letta (Formerly MemGPT)
	• What it is: An advanced platform for stateful LLM services and agents.
	• Why it's great for companions: It implements the core "MemGPT" research paper paradigm, allowing the AI to treat memory like an operating system's RAM/Hard Drive. The chatbot can actively choose to self-edit its own memory blocks mid-conversation. They also maintain a specific letta-chatbot-example template designed for stateful web chat.
• getzep / graphiti (Zep's Core Memory Architecture)
	• What it is: An open-source Python framework for building and querying temporal context graphs.
	• Why it's great for companions: Unlike static vector databases, Graphiti structures memory over a timeline. It builds relationship webs that natively map out how entities, facts, and emotional connections evolve over time.

2. Specialized & Local-First Companion Frameworks

If you are looking for codebases dedicated exclusively to the unique nuances of "relationship/companion" AI rather than business agents, look here:
• hanamorix / companion-emergence (Highly Active/Recent)
	• What it is: A local-first AI companion framework featuring persistent SQLite storage with Hebbian edges between memories, an emotional state vector, and "dreaming."
	• Why it's great for companions: It explicitly targets the problem of "conversation bloating". It features a native conversation compaction engine where older chat turns fade into a running first-person summary while raw history gracefully archives. It also simulates a "sleep/dream consolidation" threshold to clean up or link text threads.
• LucieEveille / kiwi-mem (AI Companion Memory Gateway)
	• What it is: A self-hosted memory proxy gateway built specifically for companion frontends like SillyTavern.
	• Why it's great for companions: It acts as an OpenAI-compatible API bridge that transparently injects "memory heat," calendar-level summaries, and dream sleep consolidation into any standard chatbot request.
• akitaonrails / ai-memory
	• What it is: A native, localized service providing long-term structural storage through Model Context Protocol (MCP) hooks and SQLite.
	• Why it's great for companions: Super lightweight, runs completely locally on your system, and exposes its background memory-compaction features via a clean desktop menubar UI and API endpoints.
• ayushchhipa1509 / Companion-AI
	• What it is: A modular memory and personality engine demonstration.
	• Why it's great for companions: Excellent code reference for structured output parsing. It explicitly isolates memory extraction (parsing 30-message rolling windows for user habits, triggers, and preferences) and pairs it directly with a "Personality Transformation Engine".
Are you leaning toward a production-heavy infrastructure (like Mem0 or Letta) that you can build a custom front-end around, or a local-first, specialized companion stack (like companion-emergence) to tinker with experimental features like emotional vectors?