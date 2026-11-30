"""Corrected NL2Context campaign: each method queries tools before its own actor."""

import hashlib
import json
import sqlite3
import time
from collections import Counter
from contextlib import closing
from pathlib import Path
from urllib.request import urlopen

import agentic_systems as toolkit

from .adapter_experiment import metered_transport
from .campaign_order import method_order
from .catalog_context import (
    INSTRUCTIONS,
    L3_ROUTING_PROFILE,
    Catalog,
    build_catalog,
    build_nl2context,
    decision_schema,
    requested_years,
    validate_decision,
)
from .coverage import PROFILE, validate_coverage
from .ollama import LANGUAGE_MODEL


def run_tool_context_campaign(
    reference, database, destination, max_candidates=8, max_input_bytes=3300
):
    root = Path(destination)
    root.mkdir(parents=True, exist_ok=False)
    (root / "evidence").mkdir()
    if toolkit.__version__ != "2.1.9":
        raise ValueError("SDK 2.1.9 required")

    def filehash(path):
        h = hashlib.sha256()
        with Path(path).open("rb") as f:
            for block in iter(lambda: f.read(1024 * 1024), b""):
                h.update(block)
        return h.hexdigest()

    database = Path(database)
    reference = Path(reference)
    checks = json.loads((database.parent / "checksums.json").read_text())
    if filehash(database) != checks[database.name]:
        raise ValueError("Source reference changed")
    golden = json.loads(reference.read_text())
    with urlopen("http://127.0.0.1:11434/api/tags", timeout=10) as response:
        inventory = json.load(response)
    pinned = json.loads(Path("configs/ollama.adapter.verified.json").read_text())
    actual = next(
        m["digest"] for m in inventory["models"] if m["name"] == LANGUAGE_MODEL
    )
    if actual != pinned["digest"]:
        raise ValueError("Selected model changed")
    build_catalog(database, root / "catalog.sqlite")
    catalog = Catalog(root / "catalog.sqlite", max_candidates=max_candidates)
    frozen = {
        "composition": "tool-first-v5-constrained-obligations",
        "sdk": "2.1.9",
        "provider": "ollama-runtime",
        "framework": "native",
        "model": LANGUAGE_MODEL,
        "digest": actual,
        "reference_sha256": filehash(reference),
        "source_sha256": filehash(database),
        "catalog_sha256": filehash(root / "catalog.sqlite"),
        "request_cap": 20,
        "case_order": {
            c["case_id"]: method_order(c, "context") for c in golden["cases"]
        },
        "max_candidates": max_candidates,
        "input_budget_bytes": max_input_bytes,
        "output_tokens": 512,
        "turns": 1,
        "retries": 0,
        "concurrency": 1,
        "instructions": INSTRUCTIONS,
        "schema_template": decision_schema(),
        "schema_policy": "Per-query admissible action/ID/measure domains and cardinalities derived from metadata obligations; actual schema archived per packet",
        "l3_routing_profile": L3_ROUTING_PROFILE,
        "catalog_implementation_sha256": filehash(
            Path(__file__).with_name("catalog_context.py")
        ),
        "coverage_profile": PROFILE,
        "coverage_implementation_sha256": filehash(
            Path(__file__).with_name("coverage.py")
        ),
        "temporal_owner": "explicit-year-tool-v1; not model extraction",
        "scope": "Independent question -> flat catalog Tool or L3/L2 Tools -> compact payload -> model selection. Metadata FTS5 profile; no embeddings or NL2SQL calls.",
    }
    (root / "frozen.json").write_text(json.dumps(frozen, indent=2), encoding="utf-8")
    reports = []
    with (
        metered_transport(root, cap=20, max_message_bytes=max_input_bytes),
        closing(
            sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db,
    ):
        db.row_factory = sqlite3.Row
        for case in golden["cases"]:
            for method in method_order(case, "context"):
                started = time.perf_counter()
                result = build_nl2context(
                    method, catalog, max_input_bytes=max_input_bytes
                ).run({"question": case["question"]}, timeout_s=150)
                (root / "evidence" / f"{case['case_id']}.{method}.run.json").write_text(
                    json.dumps(result.evidence(), indent=2), encoding="utf-8"
                )
                report = {
                    "case_id": case["case_id"],
                    "method": method,
                    "model_ok": False,
                    "passed": False,
                    "validation_errors": result.data.get("validation_errors", []),
                }
                if result.ok and result.data.get("model_ok"):
                    data = result.data
                    decision = data["decision"]
                    validate_coverage(
                        validate_decision(
                            case["question"], decision, data["packet"]["mapping"]
                        ),
                        data["packet"]["payload"]["coverage"],
                    )
                    keys = data["selected_series"]
                    rows = []
                    missing = False
                    for key in keys:
                        for year in decision["years"]:
                            observed = db.execute(
                                "SELECT row_id FROM observations WHERE series_id=? AND year=?",
                                (key, year),
                            ).fetchall()
                            rows.extend(r[0] for r in observed)
                            missing = missing or not observed
                    action = {
                        "clarify": "clarify",
                        "unresolved": "unresolved_series",
                        "incomplete": "incomplete",
                        "select": "missing_observation" if missing else "answer",
                    }[decision["action"]]
                    expected = [r["row_id"] for r in case["expected_rows"]]
                    contexts = sorted(
                        {
                            c["table_code"]
                            for c in data["retrieval_evidence"]["candidates"]
                            if c["series_id"] in keys
                        }
                    )
                    metrics = {
                        "years_exact": sorted(decision["years"])
                        == requested_years(case["question"]),
                        "action_exact": action == case["expected_action"],
                        "series_exact": set(keys) == set(case["expected_series"]),
                        "rows_exact": Counter(rows) == Counter(expected),
                        "unsupported_exact": set(decision["unsupported"])
                        == set(case["unresolved_measures"])
                        if case["expected_action"] == "incomplete"
                        else True,
                    }
                    if action == "clarify":
                        alternatives = {
                            data["packet"]["mapping"][i]
                            for i in decision["ambiguity_ids"]
                        }
                        metrics["alternatives_exact"] = alternatives == set(
                            case["candidate_series"]
                        )
                    report.update(
                        model_ok=True,
                        passed=all(metrics.values()),
                        metrics=metrics,
                        action=action,
                        contexts=contexts,
                        selected_series=keys,
                        row_ids=rows,
                        candidates_included=data["packet"]["candidates_included"],
                        truncated=data["packet"]["payload"]["truncated"],
                        input_bytes=data["packet"]["input_bytes_upper_bound"],
                    )
                report["elapsed_ms"] = (time.perf_counter() - started) * 1000
                reports.append(report)
                (root / "results.json").write_text(
                    json.dumps(reports, indent=2), encoding="utf-8"
                )
    attempts = 0
    if (root / "budget.sqlite").exists():
        with closing(sqlite3.connect(root / "budget.sqlite")) as db:
            attempts = db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
    summary = {
        "attempts": attempts,
        "results": len(reports),
        "flat_passed": sum(r["passed"] for r in reports if r["method"] == "flat"),
        "hkb_passed": sum(r["passed"] for r in reports if r["method"] == "hkb"),
    }
    (root / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (root / "checksums.json").write_text(
        json.dumps(
            {p.relative_to(root).as_posix(): filehash(p) for p in root.rglob("*.json")},
            indent=2,
        ),
        encoding="utf-8",
    )
    return summary
