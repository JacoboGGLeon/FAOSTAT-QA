# Local Models

The selected initial profile for an 8 GiB GPU and approximately 16 GiB system RAM is:

- **Embeddings:** `qwen3-embedding:0.6b`.
- **Language:** `qwen3:4b-instruct-2507-q4_K_M` (the existing local Instruct Q4 tag).
- **Output language:** American English (`en-US`).

This pair is for initial smoke tests of model connectivity, structured output, and
evidence flow. It passed the native Ollama embedding and structured extraction smoke tests;
see evidence/local-smoke-001. SDK actor-adapter acceptance remains pending.
A smoke test does not establish retrieval or answer accuracy. The same pair must
be used for both retrieval methods.

Other models below are optional future comparisons, not replacements for the
selected profile.

| Role | Model/tag | Published file size | Use |
|---|---|---:|---|
| Embedding default | `qwen3-embedding:0.6b` | 639 MB | Multilingual card and question retrieval |
| Embedding comparison | `embeddinggemma:300m` | 622 MB | Alternate small multilingual embedding family |
| Selected language | `qwen3:4b-instruct-2507-q4_K_M` | approximately 2.5 GB locally | Initial Instruct Q4 profile; verify its local digest |
| Language comparison | `qwen3:8b` | 5.2 GB | Compare accuracy, latency and GPU memory with the same prompts |
| SQL comparison | `qwen2.5-coder:7b` | 4.7 GB | Separate candidate for later NL2SQL experiments |
| Newer family comparison | `qwen3.5:4b` | platform-dependent, approximately 3.3–4.0 GB | Additional candidate; verify actual artifact/capabilities before use |

Official catalog sources, consulted 2026-11-29:

- https://ollama.com/library/qwen3-embedding:0.6b
- https://ollama.com/library/embeddinggemma
- https://ollama.com/library/qwen3:4b
- https://ollama.com/library/qwen3:8b
- https://ollama.com/library/qwen2.5-coder:7b
- https://ollama.com/library/qwen3.5:4b

The development machine already has `qwen3:4b`, `qwen3:8b` and local Qwen3 4B
Instruct Q4/Q8 tags. Custom/local tags are not guaranteed to be pullable by others.
No embedding model was listed at initial inventory inspection; the selected
embedding model was subsequently downloaded for the recorded smoke test. Cloud aliases are not local
inference and are excluded from this profile.

Start with a 4B language model, a bounded context and concurrency one. Initially
precompute embeddings and unload the embedding model before language generation.
File sizes do not include KV cache, workspace or the display's GPU memory. Actual
GPU residency and speed must be measured; fitting a file is not proof of fitting
the whole workload.

Hold embedding model, query/document formatting, vector normalization and L2
metadata constant when attributing differences to HKB versus flat retrieval.
An embedding-model change is a separate experimental axis. Compare language
models with the same retriever and SQL constraints.

Setup for the selected profile:

```sh
ollama pull qwen3-embedding:0.6b
ollama show qwen3:4b-instruct-2507-q4_K_M
```

The language tag is already installed on the development machine. On other
machines, import or obtain that exact artifact and tag rather than substituting
`qwen3:4b`. The official `qwen3:4b` catalog entry is a separate model reference.

Before live execution, record the full model digests from `/api/tags`, Ollama and
SDK versions, quantization, language/framework route, prompt hash, context/output
limits and an explicitly approved persistent request cap. Failed requests count.
The example configuration disables inference by default. No quality or tool-use
acceptance is inferred merely from a model's catalog capabilities.
