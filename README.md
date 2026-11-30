# FAOSTAT-QA

Evidence-based evaluation of interchangeable tabular retrieval methods.

FAOSTAT-QA is the benchmark and Python package. HKB is one retrieval method;
`fao2hkb` is a separate upstream data generator. The shared execution path is:

```text
question + frozen QuerySpec -> NL2Context [flat | HKB]
                           -> NL2SQL [common parameterized builder]
                           -> SQLite -> answer with source evidence
```

Project-authored text and model explanations use **American English (en-US)**.
Original source evidence retains its published language and spelling.

## Current alpha

- Agentic Systems **2.1.9**, with its matching bundled authoring skill.
- Typed QuerySpec, Retriever, ObservationStore and BenchmarkCase contracts.
- Flat catalog and HKB context-first retrieval over exactly the same cards.
- Exact measure matching plus entity, context, unit and source filters. This
  initial profile does not yet implement BM25, dense ranking or natural-language
  QuerySpec generation; context restrictions are frozen benchmark inputs.
- Source-aware observations, read-only SQLite and the same parameterized SQL.
- Separate unresolved identities, ambiguous identities, missing observations and
  conflicting observations. An unresolved identity keeps the comparison incomplete.
- External Eval checks contexts, series, full observation evidence and answer status;
  reports omissions, false positives, examined cards and stage latency.
- Local Ollama actor declarations and a budgeted embedding client. The native
  endpoint smoke tests passed; dense retrieval and SDK actor-adapter acceptance
  remain pending.

## Install and run locally

From the repository root, using Python 3.10 or newer (3.12 recommended):

```sh
python -m venv .venv
# Activate .venv using your shell's normal command.
python -m pip install -e '.[dev,ollama]'
python -m pytest -q
faostat-qa demo --output demo.json
```

The demo is explicitly **synthetic**. Both methods should pass its evidence checks.
The original question is retained, while the first experiment uses a supplied,
frozen QuerySpec. This is not a demonstration of model-based NL understanding.

Import a separately generated schema-2 snapshot:

```sh
faostat-qa import-hkb-v2 /path/to/snapshot faostat.sqlite
faostat-qa evaluate faostat.sqlite /path/to/benchmark-case.json --output report.json
```

Import verifies file hashes and schema/domain/snapshot linkage. It does not certify
the data against independent FAOSTAT source editions. The benchmark reference
belongs outside solver Context. Existing database destinations are not overwritten.

## Ollama and model selection

The selected initial profile uses `qwen3-embedding:0.6b` for embeddings and
`qwen3:4b-instruct-2507-q4_K_M` for language. The language tag already exists on
the development machine; other machines need the same artifact/tag.
See [model options](docs/models.md) and [the example profile](configs/ollama.local.json).
Model file sizes are not peak VRAM requirements. Freeze digests, prompt versions,
context limits and a persistent request budget before a live campaign.

The embedding client uses `/api/embed`; language actors use Agentic Systems
`ollama-runtime` with the `native` actor. The language factory only constructs an
actor: a metered, consented live experiment runner remains future work. No cloud
fallback or automatic model download is configured.

## Development and release

```sh
python -m build
python -m twine check dist/*
```

GitHub repository: https://github.com/JacoboGGLeon/FAOSTAT-QA
Python distribution: `faostat-qa`; import: `faostat_qa`; CLI: `faostat-qa`.
Version `0.1.0a1` is an initial candidate, not a PyPI publication claim.
See [release setup](docs/release.md), [ADR-0001](docs/ADR-0001.md) and
[validation scope](docs/validation.md).


## Scaffold and Run a Local Experiment

The library owns the reusable setup and execution logic:

```sh
faostat-qa scaffold runs/local-smoke
faostat-qa smoke runs/local-smoke
```

The generated directory contains application.py, experiment.json, README.md, and
an evidence directory. Running application.py is an alternative entry point.
The run freezes model digests and the JSON schema in frozen.json, records a
persistent two-request budget, and saves raw responses, Tool RunResults, invariant
checks, timing, and summary.json. Existing projects and attempted runs are never
overwritten. These native Ollama endpoint checks are separate from acceptance of
the SDK's ollama-runtime actor adapter. See the experiment scaffolding decision
in ADR-0001 and the recorded local evidence under docs/evidence/local-smoke-001.


## Adapter and Vector Index Acceptance

`faostat-qa adapter-smoke PATH` exercises the actual `ollama-runtime`/`native`
route. The first recorded campaign passed structured output and executed the
required Tool, but finalization failed because its one-turn configuration was
insufficient. The corrected three-request/two-turn profile subsequently passed both stages;
see configs/ollama.adapter.verified.json and docs/evidence/ollama-adapter-002. See ADR-0001 and docs/evidence/ollama-adapter-001 for the original failure.
Do not rerun a live campaign without a separately approved persistent budget.

The local open-weight profile uses SQLite plus sqlite-vec 0.1.9.
`SQLiteVecIndex` provides exact cosine search with context/key filters; FAISS is a
possible alternate index, independent of the flat/HKB retrieval strategy. Dense
ranking is not yet wired into the metadata retrievers.


## Source Ground Truth and Golden Reference

The library generates method-independent references directly from original CSVs:

```sh
faostat-qa ground-truth GT.zip QI.zip runs/new-reference
faostat-qa verify-reference runs/new-reference GT.zip QI.zip
```

It creates source.sqlite, observations.jsonl, coverage.json, manifest.json,
golden.json, and checksums.json in a new directory. The initial frozen suite is
[benchmarks/rice-v1](benchmarks/rice-v1/README.md). Model evaluation has not been
run against it. Source-grounded SQL/CSV verification does not replace independent
human adjudication or verification against a separate FAOSTAT edition.


## Ten-Case Model Campaign

```sh
faostat-qa golden-campaign benchmarks/rice-v1/golden.json runs/ground-truth-004/source.sqlite runs/new-campaign
```

Campaign 001 retained all 20 attempts. NL2Context was configuration-blocked by
4,096-token context limits before flat/HKB could run. Isolated NL2SQL passed 5/10
cases with reference-selected metadata; this is not an end-to-end score for each
retriever. See ADR-0001 and docs/evidence/golden-campaign-001/analysis.json.
Do not silently rerun campaigns or widen budgets. Solver inputs exclude golden
answers, SQL, values, and observation row IDs.


## Tool-First NL2Context

The default `golden-campaign` now uses two independent tool-first compositions:

```text
Flat: question -> catalog search Tool -> bounded payload Tool -> model selection
HKB:  question -> L3 Tool -> scoped L2 Tool -> bounded payload Tool -> model selection
```

The catalog is a separate metadata-only SQLite database, with a shared global
FTS5 BM25 index. No observations, golden answers, or full catalog enter the actor.
The SDK's automatic lineage carries bounded handles/statistics rather than raw
lookup records. Both the packer and transport guard constrain actual model input.
`--max-candidates` (default 8, maximum 16) and `--input-budget-bytes` (default and
maximum 3300) are explicit experiment parameters. Oversized requests fail closed.

This new runner is NL2Context-only; SQL quality under recovered context remains a
separate campaign. Use `--composition legacy` only to reproduce the original
shared-interpretation/isolated-SQL experiment. Do not compare its scores as if its
composition were identical. The notebook design reference and new composition
are recorded in ADR-0001 before any live retest. Only offline infrastructure and
simulated-transport checks have been run for this change; no accuracy is claimed.


Tool-first v2 uses compact JSON-encoded row arrays and rejects oversized packets instead of silently dropping candidates. Semantic validation requires exact explicit observation years (excluding labeled index bases) and coherent action fields before evaluation. Year ranges and implicit dates are outside this initial temporal profile. The new profile has offline acceptance only; prior live scores remain historical.


V3 assigns supported explicit observation-year parsing to the catalog preparation Tool. The actor selects candidates without a years field; the composed decision records raw actor output and Tool temporal provenance separately. This changes temporal ownership and must not be scored as model year extraction. Unsupported temporal expressions fail before inference. V3 currently has offline acceptance only.


V4 adds an explicit English rice-metadata obligation profile. Shared Tools filter matching measures before the candidate cap and expose area/measure options; validation rejects omitted coverage, guessed ambiguity and invalid missing-measure labels. This is a bounded lexical policy, not general semantic understanding. Incomplete retrieval/context scopes fail before inference. Future V4 scores must remain separate from V3. Only offline acceptance has run; see ADR-0001 and coverage-offline-002.


V5 derives per-query admissible output domains/cardinalities from metadata obligations. Each actual schema is archived with its packet. Agentic Systems 2.1.9 native output_schema adds instructions and post-validation; this route does not request Ollama constrained decoding. The supported policy determines the result, so future V5 scores measure bounded policy compliance rather than unconstrained semantic selection. Offline acceptance only; see ADR.


Generate SQL from archived accepted recovery with the same actor for both methods:

```sh
faostat-qa recovered-sql-campaign benchmarks/rice-v1/golden.json runs/ground-truth-004/source.sqlite docs/evidence/tool-first-v5-live-001 runs/new-sql-campaign
```

This command performs up to twenty independent local-model requests and must be explicitly authorized. It verifies archived context hashes and supplies only recovered metadata, resolution and years. SQL execution is read-only and scoped; golden rows/SQL never enter the generator. Identical projected contexts test generator repeatability rather than retriever differences.


The recovered SQL command now uses the V2 symbolic-binding profile: the actor generates SQL plus ordered parameter_refs, and an Agentic Systems Tool binds full native identities/years outside the model output. Missing/duplicate references and incomplete observed coverage fail validation; no generated SQL is repaired. This is a changed generation contract with offline acceptance only. Historical V1 evidence remains preserved; see ADR and sql-binding-offline-001.
