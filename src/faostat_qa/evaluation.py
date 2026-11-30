from __future__ import annotations

import json

import agentic_systems as toolkit

from .contracts import BenchmarkCase, Execution, Retrieval


def score(result, case: BenchmarkCase):
    if not result.ok:
        return {"passed": False, "execution_failed": True}
    retrieval = Retrieval.model_validate(result.data["retrieval"])
    execution = Execution.model_validate(result.data["execution"])
    predicted_series = {
        s.candidates[0].series_key
        for s in retrieval.selections
        if s.status == "resolved"
    }
    expected_series = set(case.expected_series)
    predicted_rows = {
        json.dumps(row.model_dump(), sort_keys=True) for row in execution.rows
    }
    expected_rows = {
        json.dumps(row.model_dump(), sort_keys=True) for row in case.expected_rows
    }
    metrics = {
        "contexts_exact": set(retrieval.contexts_selected)
        == set(case.expected_contexts),
        "series_exact": predicted_series == expected_series,
        "rows_exact": predicted_rows == expected_rows,
        "status_exact": result.data["answer_status"] == case.expected_status,
        "series_omissions": len(expected_series - predicted_series),
        "row_omissions": len(expected_rows - predicted_rows),
        "series_false_positives": len(predicted_series - expected_series),
        "row_false_positives": len(predicted_rows - expected_rows),
        "unresolved_series": sum(
            s.status == "unresolved_series" for s in retrieval.selections
        ),
        "ambiguous_series": sum(
            s.status == "ambiguous_series" for s in retrieval.selections
        ),
        "missing_observations": len(execution.missing_observations),
        "conflict_periods": len(execution.conflict_periods),
        "candidates_examined": retrieval.candidates_examined,
        "latency_seconds": {
            stage: result.data[stage + "_seconds"]
            for stage in ("retrieval", "sql", "execution")
        },
    }
    metrics["passed"] = all(
        metrics[name]
        for name in ("contexts_exact", "series_exact", "rows_exact", "status_exact")
    )
    return metrics


def build_eval(system, case: BenchmarkCase, snapshot_id: str):
    if case.snapshot_id != snapshot_id:
        raise ValueError("Benchmark snapshot does not match store")

    def acceptance(result, record):
        metrics = score(result, case)
        return {"ok": metrics["passed"], "metrics": metrics}

    return toolkit.Eval(
        case.case_id,
        unit=system,
        cases=(
            {
                "input": {"question": case.question, "query": case.query.model_dump()},
                "expected": {"ok": True},
            },
        ),
        checks=(acceptance,),
    )
