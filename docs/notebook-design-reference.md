# Notebook Design Reference

Reference: `[NL2SQL][v4].ipynb`, supplied by the user. Reviewed statically; no cells
or installation commands were executed. The notebook is not copied into the repo.

Adopted patterns: structured catalog items; separate retrieval/ranking and payload
construction; bounded candidate counts; read-only execution; explicit saved traces.
Relevant modules in the notebook: catalog_kb.py, retriever.py, builder.py, sql_gen.py,
sql_exec.py, and agent.py. Its hybrid BM25/FAISS implementation is inspiration for
separation of responsibilities, not code imported into this lexical SQLite profile.

Not adopted: embedded configuration/credentials, cloud OpenAI clients, private
business catalog, separate intent/router graph, or notebook shell side effects.
FAOSTAT-QA keeps Ollama, Agentic Systems 2.1.9, SQLite/sqlite-vec, and its fixed flow.

Notebook SHA-256 (provenance only): `513deb4c9337b9f6c8232c812fc25b4634407a6c6fc64d2784ed180f10e1138f`.
