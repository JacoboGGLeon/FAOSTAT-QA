# Rice Expanded V1

This offline benchmark adds real FAOSTAT metadata and observations to the pinned rice snapshot. The reference contains ten questions, including three that need rice production, methane emissions, and a production index. The other cases cover one or two tables, ambiguity, an absent year, and an incompatible unit. The three-table cases exercise the current HKB L3 table cap.

The builder copies the previously pinned rice SQLite database and imports local ZIP slices for 2019–2021. QCL contributes only rice item code 27. Deflators, land use, population, and temperature supply the wider catalog. The source manifest in the offline archive records the ZIP hashes and precise selections. These are a local composite of downloaded editions.

Run from the repository root with FAOSTAT-QA and its Ollama extra installed. Use new destination paths.

```powershell
python benchmarks/rice-expanded-v1/build_source.py C:\path\to\downloads runs/rice-expanded-source-new
python benchmarks/rice-expanded-v1/freeze.py runs/rice-expanded-source-new/source.sqlite runs/rice-expanded-source-new/golden.verify.json
python -c "import json; from pathlib import Path; assert json.loads(Path('runs/rice-expanded-source-new/golden.verify.json').read_text()) == json.loads(Path('benchmarks/rice-expanded-v1/golden.json').read_text())"
python benchmarks/rice-expanded-v1/validate_offline.py runs/rice-expanded-source-new/source.sqlite runs/rice-expanded-offline-new
```

The offline runner uses the production retrieval graphs, V3 SQL actor declaration, compiler Tool, and scoped SQLite execution. The two model decisions are deterministic fixtures. Socket access is blocked. An upstream rejection counts as a failed reference case and receives no SQL call. For local catalog timings, the runner warms both paths, makes 20 measurements per case and method with alternating start order, and reports the seven common successful cases separately from all ten cases.

For a live repetition using the pinned Ollama profile, use fresh destination paths. The SQL flag keeps each upstream rejection in the results and skips its actor and compiler calls.

```powershell
faostat-qa golden-campaign benchmarks/rice-expanded-v1/golden.json runs/rice-expanded-source-new/source.sqlite runs/rice-expanded-context-new
faostat-qa recovered-sql-campaign benchmarks/rice-expanded-v1/golden.json runs/rice-expanded-source-new/source.sqlite runs/rice-expanded-context-new runs/rice-expanded-sql-new --record-rejections
```
