# Project instructions

Use the bundled Agentic Systems **2.1.9** authoring skill at
`.agents/skills/agentic-systems/SKILL.md`; inspect installed SDK signatures.

FAOSTAT-QA is the benchmark. HKB is one method among interchangeable retrievers.
Keep corpus generation independent, and reference evidence independent of HKB.
Never represent synthetic fixtures as FAOSTAT ground truth. Preserve source,
unit and original observation evidence. Keep unresolved identities distinct from
verified series with missing observations. Solver Context must not contain gold.

Prefer codebase-memory-mcp for code discovery. Run its indexer for a new project.
Use external Eval checks and result.evidence() exports. Live inference requires
explicit model/digest selection and an approved persistent request budget.

## Project language

Use American English (`en-US`) for project-authored documentation, comments,
CLI messages, prompts, examples, release notes, and commit/PR descriptions.
Use American spelling, such as catalog, behavior, color, and serialization.
Preserve proper names and original FAOSTAT labels, notes, codes, and units;
do not translate source evidence. Multilingual benchmark questions are allowed
when explicitly identified as benchmark data.

## Initial local model profile

- Embeddings: `qwen3-embedding:0.6b`.
- Language: `qwen3:4b-instruct-2507-q4_K_M`.

Use this pair for the initial smoke tests. Keep it constant across retrieval
methods. Do not silently substitute models or treat a smoke test as an accuracy
benchmark. Record exact model digests before live inference.
