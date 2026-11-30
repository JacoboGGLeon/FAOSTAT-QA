# Rice Routing V1

Ten new cases for the current Flat and HKB rice catalog paths. Four matched wording pairs test methane recall in a cross-table request. Two controls cover ambiguity and a missing observation year.

The reference uses explicit source predicates on the pinned ground-truth-004 snapshot. The original freeze and punctuation-only refreeze are recorded in ADR-0001. To verify the fixed reference from the repository root with FAOSTAT-QA installed:

```powershell
python -c "import json, runpy; from pathlib import Path; assert runpy.run_path('benchmarks/rice-routing-v1/freeze.py')['build']() == json.loads(Path('benchmarks/rice-routing-v1/golden.json').read_text())"
```

Run offline with Agentic Systems 2.1.9 and the Ollama extra installed. The source database and its checksum manifest must be present in runs/ground-truth-004. Choose a new destination directory.

```powershell
python benchmarks/rice-routing-v1/validate_offline.py runs/rice-routing-v1-offline-new
```

The original lexical router scored Flat 10/10 and HKB 6/10. The measure-compatible router scores 10/10 for both methods in this offline run. See ADR-0001 for the comparison. The SDK actor uses mocked HTTP responses. The production compiler and read-only execution run against the local source with sockets disabled.
