"""Library-owned experiment scaffolding and bounded local smoke acceptance."""

import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from urllib.request import Request, urlopen

import agentic_systems as toolkit
import pydantic

from .ollama import EMBEDDING_MODEL, LANGUAGE_MODEL


def scaffold(destination):
    root = Path(destination)
    root.mkdir(parents=True, exist_ok=False)
    (root / "evidence").mkdir()
    (root / "application.py").write_text(
        '"""Run the library-owned local experiment from this project directory."""\n'
        "import json\nfrom pathlib import Path\nfrom faostat_qa.experiments import smoke\n"
        'if __name__ == "__main__":\n    print(json.dumps(smoke(Path(__file__).parent), indent=2))\n',
        encoding="utf-8",
    )
    config = {
        "sdk": "2.1.9",
        "endpoint": "http://127.0.0.1:11434",
        "embedding_model": EMBEDDING_MODEL,
        "language_model": LANGUAGE_MODEL,
        "request_cap": 2,
        "output_language": "en-US",
    }
    (root / "experiment.json").write_text(
        json.dumps(config, indent=2), encoding="utf-8"
    )
    (root / "README.md").write_text(
        "# Local Smoke Experiment\n\nRun `faostat-qa smoke .` from this directory. Evidence and the persistent two-request budget remain here. Existing experiments are never overwritten. This checks connectivity and structure, not benchmark accuracy.\n",
        encoding="utf-8",
    )
    return str(root)


class StructuredQuery(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid", strict=True)
    item: str
    element: str
    unit: str
    year: int


def smoke(destination):
    root = Path(destination)
    config = json.loads((root / "experiment.json").read_text())
    if any((root / "evidence").glob("*.run.json")):
        raise ValueError(
            "An attempted experiment cannot be overwritten; inspect its evidence"
        )
    if toolkit.__version__ != "2.1.9" or config["sdk"] != "2.1.9":
        raise ValueError("SDK version mismatch")
    if (
        config["endpoint"] != "http://127.0.0.1:11434"
        or config["request_cap"] != 2
        or config["embedding_model"] != EMBEDDING_MODEL
        or config["language_model"] != LANGUAGE_MODEL
    ):
        raise ValueError("Smoke profile must match the selected, bounded local profile")
    evidence = root / "evidence"

    def request(path, payload=None):
        req = Request(
            config["endpoint"] + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Content-Type": "application/json"},
        )
        with urlopen(req, timeout=120) as response:
            return json.load(response)

    inventory = request("/api/tags")
    selected = {
        name: next(m["digest"] for m in inventory["models"] if m["name"] == name)
        for name in (EMBEDDING_MODEL, LANGUAGE_MODEL)
    }
    frozen = {
        **config,
        "digests": selected,
        "schema": StructuredQuery.model_json_schema(),
    }
    manifest = root / "frozen.json"
    if manifest.exists() and json.loads(manifest.read_text()) != frozen:
        raise ValueError("Frozen profile changed")
    manifest.write_text(json.dumps(frozen, indent=2), encoding="utf-8")

    def reserve(stage):
        with closing(sqlite3.connect(root / "budget.sqlite")) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS attempts(stage TEXT PRIMARY KEY, started REAL)"
            )
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] >= 2:
                raise RuntimeError("Two-request budget exhausted")
            db.execute("INSERT INTO attempts VALUES (?,?)", (stage, time.time()))

    @toolkit.tool
    def embeddings() -> dict:
        reserve("embeddings")
        start = time.perf_counter()
        response = request(
            "/api/embed",
            {
                "model": EMBEDDING_MODEL,
                "input": [
                    "Rice cultivation methane emissions",
                    "Rice production index",
                ],
                "truncate": False,
                "keep_alive": 0,
            },
        )
        (evidence / "embeddings.raw.json").write_text(
            json.dumps(response), encoding="utf-8"
        )
        vectors = response["embeddings"]
        import math

        passed = (
            len(vectors) == 2
            and len(vectors[0]) > 0
            and len(vectors[0]) == len(vectors[1])
            and all(math.isfinite(x) for v in vectors for x in v)
        )
        return {
            "passed": passed,
            "dimensions": len(vectors[0]),
            "seconds": time.perf_counter() - start,
        }

    @toolkit.tool
    def structured_output() -> dict:
        reserve("structured-output")
        start = time.perf_counter()
        response = request(
            "/api/chat",
            {
                "model": LANGUAGE_MODEL,
                "messages": [
                    {
                        "role": "system",
                        "content": "Extract only the requested fields. Use American English. Return JSON matching the supplied schema.",
                    },
                    {
                        "role": "user",
                        "content": "Extract: item Rice Cultivation; element Emissions (CH4); unit kt; year 2005.",
                    },
                ],
                "format": StructuredQuery.model_json_schema(),
                "stream": False,
                "keep_alive": 0,
                "options": {"temperature": 0, "num_predict": 256, "num_ctx": 4096},
            },
        )
        (evidence / "structured-output.raw.json").write_text(
            json.dumps(response), encoding="utf-8"
        )
        parsed = StructuredQuery.model_validate_json(response["message"]["content"])
        return {
            "passed": parsed.model_dump()
            == {
                "item": "Rice Cultivation",
                "element": "Emissions (CH4)",
                "unit": "kt",
                "year": 2005,
            },
            "parsed": parsed.model_dump(),
            "seconds": time.perf_counter() - start,
        }

    outcomes = {}
    for name, operation in [
        ("embeddings", embeddings),
        ("structured-output", structured_output),
    ]:
        result = operation.run()
        (evidence / (name + ".run.json")).write_text(
            json.dumps(result.evidence(), indent=2), encoding="utf-8"
        )
        outcomes[name] = {
            "ok": result.ok,
            "data": result.data,
            "invariants": result.check_invariants().to_dict(),
        }
    (root / "summary.json").write_text(json.dumps(outcomes, indent=2), encoding="utf-8")
    return outcomes
