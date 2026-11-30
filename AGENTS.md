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
