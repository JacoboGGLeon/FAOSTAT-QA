# Rice Heldout V1

Ten new questions for the frozen measure-compatible HKB router and the shared V3 SQL compiler. The cases cover additional countries and years, cross-table methane and index lookup, UNFCCC source selection, ambiguous emissions and index definitions, an incompatible unit, partial evidence, and a year with no observation. The reference uses direct source predicates over the same pinned rice snapshot. This is an additional evaluation on that snapshot.

The exact prompt list, reference outputs, and execution schedule were committed before either method ran. Odd-numbered cases run Flat first in retrieval, and even-numbered cases run HKB first. The SQL stage reverses each pair. Every method starts five times per stage. The runner reads the schedule in golden.json. Keep that order when reproducing the timings.

From the repository root with FAOSTAT-QA and its Ollama extra installed, verify the fixed reference locally:

```powershell
python -c "import json, runpy; from pathlib import Path; assert runpy.run_path('benchmarks/rice-heldout-v1/freeze.py')['build']() == json.loads(Path('benchmarks/rice-heldout-v1/golden.json').read_text())"
```

The two commands below use 20 local Ollama requests per stage with zero retries. The SQL command reads accepted context from the first run. Choose fresh destination directories.

```powershell
faostat-qa golden-campaign benchmarks/rice-heldout-v1/golden.json runs/ground-truth-004/source.sqlite runs/rice-heldout-context-new
faostat-qa recovered-sql-campaign benchmarks/rice-heldout-v1/golden.json runs/ground-truth-004/source.sqlite runs/rice-heldout-context-new runs/rice-heldout-sql-new
```

Reference acceptance uses the recorded intent and source rows. Per-case elapsed time includes actor and stage execution work, validation, and raw per-case evidence writes. SDK client duration isolates the model call from local stage work. Stage sums pair measurements from the two separate passes. See ADR-0001 for the measured comparison.
