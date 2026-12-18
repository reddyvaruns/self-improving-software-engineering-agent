# Persistent memory architecture and fallback

## Data ownership

- PostgreSQL is the source of truth for structured application data and memory records. `agent_memories` stores the UUID, type, full text, JSON metadata, timestamps, and vector-index state.
- ChromaDB stores only the semantic index. In Compose, a dedicated Chroma server stores it in the named persistent `chroma_data` volume at `/data`; API and worker connect over `CHROMA_SERVER_URL`. Direct single-process development can use `CHROMA_PERSIST_DIRECTORY` (default `${STORAGE_ROOT}/chroma`) for embedded persistence. Chroma IDs and `postgres_memory_id` metadata contain the canonical PostgreSQL UUID.
- Semantic search embeds the query, searches Chroma using cosine distance, applies a Chroma metadata filter for the requesting user, converts distance to a similarity score (`1 - distance`), then resolves the returned UUIDs against PostgreSQL. Returned content and metadata therefore come from PostgreSQL; user filtering happens before ranking so other users' memories cannot consume the result limit.
- No pgvector extension is used or created. The PostgreSQL table/index DDL does not execute `CREATE EXTENSION`.

## Embedding providers

`EmbeddingProvider` is the interface. `OpenAICompatibleEmbeddingProvider` implements the common `/embeddings` request/response shape and is configured separately from the chat model with `EMBEDDING_BASE_URL`, `EMBEDDING_MODEL`, and `EMBEDDING_API_KEY`. If all three are omitted, `ChromaDefaultEmbeddingProvider` uses Chroma's local all-MiniLM-L6-v2 ONNX embedder. Partial remote-provider settings fail validation instead of silently falling back. Do not assume the Groq chat key/model provides embeddings; verify any selected remote embedding endpoint independently.

Chroma calls the provider through the memory adapter. A local embedding server can be configured with its base URL and a model available on that server; embedding traffic then remains on the local network. The API must implement the compatible embeddings endpoint. The default local ONNX model is cached by Chroma on first use; Python dependency constraints keep Tokenizers below the incompatible 1.x API.

## Write, recovery, and retrieval flow

1. Insert a PostgreSQL row with `vector_status='pending'` and commit it.
2. Upsert the text into Chroma using the same UUID as the Chroma ID and as `postgres_memory_id` metadata.
3. Mark the PostgreSQL row `indexed` only after the Chroma upsert succeeds.
4. If indexing fails or the process stops between steps, the PostgreSQL row remains pending. The single background worker runs `MemoryService.recover_pending_vectors()` on startup; Chroma upsert is idempotent by ID. API replicas do not independently replay pending writes.
5. Search queries Chroma by semantic similarity, applies `MEMORY_SIMILARITY_THRESHOLD`, and loads the canonical records from PostgreSQL.

This is a recoverable two-store write, not a distributed transaction. The worker recovers pending records before processing tasks. Chroma must use a persistent volume/directory retained across restarts. Back up PostgreSQL and Chroma together; PostgreSQL remains canonical if the vector index needs rebuilding. Compose uses a server because embedded Chroma persistence is not safe to share concurrently between the API and worker processes.

## Fallback and later pgvector integration

The present fallback is PostgreSQL for relational/structured persistence plus ChromaDB for vectors. It avoids requiring pgvector in the server installation. `MemoryService` depends on the `MemoryRepository` and vector-index interfaces, so a future pgvector implementation can replace `ChromaVectorIndex` while preserving PostgreSQL record IDs and service APIs. Do not install PostgreSQL system components or issue `CREATE EXTENSION vector` as part of this fallback.

If a hosted embedding API is inaccessible, the local MiniLM fallback keeps semantic indexing/retrieval available without storing an embedding credential in `.env`. If a partial remote configuration is supplied, startup reports a configuration error and does not mask it with fallback behavior.

## Environment variables

The existing `.env` is preserved. Remote embedding credentials are optional when using the built-in local model. Configure all of the following together to select a remote provider; `.env.example` is a names-only template:

- `EMBEDDING_BASE_URL`
- `EMBEDDING_MODEL`
- `EMBEDDING_API_KEY` (use an appropriate local placeholder for a local service if it requires no auth)
- Optional: `EMBEDDING_TIMEOUT`, `CHROMA_PERSIST_DIRECTORY`
- Existing: `DATABASE_URL`, `STORAGE_ROOT`, `MEMORY_SIMILARITY_THRESHOLD`

## Verification state

The live application factory was exercised against authenticated PostgreSQL and a Chroma 1.5.3 server using its dedicated persistent Docker volume. A memory row was written through the local 384-dimensional MiniLM embedder, retrieved after the app process exited and the Chroma container restarted, and deleted afterward. An exact query scored 1.000 and a related query scored 0.807; user scoping and PostgreSQL UUID linkage were verified. The test used no synthetic database or vector-store implementation. The existing `.env` was not edited.
