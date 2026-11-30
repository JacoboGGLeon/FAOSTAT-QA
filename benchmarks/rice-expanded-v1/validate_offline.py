"""Exercise the expanded catalog and the production V3 SQL path without sockets."""

import argparse
import json
import socket
from collections import Counter
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from unittest.mock import patch

import agentic_systems as toolkit
import httpx

from faostat_qa.campaign_order import method_order
from faostat_qa.catalog_context import Catalog, build_catalog, build_nl2context
from faostat_qa.coverage import admissible_selection
from faostat_qa.golden_campaign import SQLDraft
from faostat_qa.ollama import LANGUAGE_MODEL
from faostat_qa.recovered_sql_campaign import (
    declare_generator,
    execute_scoped,
    filehash,
    recovered_input,
)
from faostat_qa.sql_binding import (
    compile_sql_selection,
    selection_plan_schema,
    symbolic_input,
)

REFERENCE = Path(__file__).with_name("golden.json")
METHODS = ("flat", "hkb")
REPEATS = 20


def write(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def deny_socket(*_args, **_kwargs):
    raise AssertionError("Network access is disabled in this offline benchmark")


def probe(catalog, question, method):
    """Measure L3 plus L2 or the Flat catalog search, with fresh read connections."""
    started = perf_counter_ns()
    route = catalog.contexts(question) if method == "hkb" else None
    found = catalog.search(question, route["contexts"] if route else None)
    return (perf_counter_ns() - started) / 1e6, route, found


def compare_timings(catalog, cases):
    # Warm every query path before measuring. Swap the starting method each round.
    for case in cases:
        for method in METHODS:
            probe(catalog, case["question"], method)
    samples = []
    for repeat in range(REPEATS):
        for case in cases:
            order = method_order(case, "context")
            if repeat % 2:
                order = order[::-1]
            for position, method in enumerate(order, 1):
                elapsed, route, found = probe(catalog, case["question"], method)
                samples.append(
                    dict(
                        round=repeat + 1,
                        case_id=case["case_id"],
                        method=method,
                        position=position,
                        elapsed_ms=elapsed,
                        scope_series=found["examined"],
                        candidate_ids=sorted(
                            row["series_id"] for row in found["candidates"]
                        ),
                        l3=route,
                        truncated=found["truncated"]
                        or bool(route and route["context_truncated"]),
                    )
                )
    return samples


def fixture_sql(payload, runtime):
    schema = selection_plan_schema(payload)
    fixture = dict(
        action=schema["properties"]["action"]["enum"][0],
        parameter_refs=schema["properties"]["parameter_refs"]["items"].get("enum", []),
    )
    requests = []

    def respond(_transport, request):
        body = json.loads(request.content)
        assert str(request.url) == "http://127.0.0.1:11434/v1/chat/completions"
        assert body["model"] == LANGUAGE_MODEL
        assert json.loads(body["messages"][-1]["content"]) == payload
        assert len(json.dumps(body["messages"]).encode()) <= 3300
        requests.append(body)
        return httpx.Response(
            200,
            json=dict(
                id="offline",
                object="chat.completion",
                created=0,
                model=LANGUAGE_MODEL,
                choices=[
                    dict(
                        index=0,
                        message=dict(role="assistant", content=json.dumps(fixture)),
                        finish_reason="stop",
                    )
                ],
                usage=dict(prompt_tokens=1, completion_tokens=1, total_tokens=2),
            ),
        )

    with patch.object(httpx.HTTPTransport, "handle_request", respond):
        result = declare_generator(payload, runtime).run(payload, timeout_s=20)
    assert result.ok and len(requests) == 1, result.errors
    return requests[0], result


def elapsed_stats(samples, ids):
    selected = [row for row in samples if row["case_id"] in ids]
    medians = {}
    for method in METHODS:
        case_medians = [
            median(
                row["elapsed_ms"]
                for row in selected
                if row["method"] == method and row["case_id"] == case_id
            )
            for case_id in sorted(ids)
        ]
        medians[method] = dict(
            cases=len(case_medians),
            median_of_case_medians_ms=median(case_medians),
            sum_scope_series_one_round=sum(
                row["scope_series"]
                for row in selected
                if row["method"] == method and row["round"] == 1
            ),
        )
    return medians


def run(database, destination):
    reference = json.loads(REFERENCE.read_text())
    assert toolkit.__version__ == "2.1.9"
    assert filehash(database) == reference["source_sha256"]
    destination.mkdir(parents=True, exist_ok=False)
    evidence = destination / "evidence"
    evidence.mkdir()
    catalog = Catalog(build_catalog(database, destination / "catalog.sqlite"))
    cases = reference["cases"]
    runtime = toolkit.runtime(
        provider="ollama-runtime",
        model=LANGUAGE_MODEL,
        endpoint="http://127.0.0.1:11434/v1",
        timeout_s=150,
        max_retries=0,
        max_turns=1,
        max_tool_calls=1,
        max_tokens=512,
        max_concurrency=1,
    )
    manifest = dict(
        source_sha256=filehash(database),
        reference_sha256=filehash(REFERENCE),
        catalog_sha256=filehash(catalog.path),
        sdk=toolkit.__version__,
        local_repeats=REPEATS,
        scope="Zero network calls; real metadata and SQL with fixture actor outputs",
        code_sha256={
            f.name: filehash(f)
            for f in (
                Path(__file__),
                *(
                    Path("src/faostat_qa") / f"{stem}.py"
                    for stem in (
                        "catalog_context",
                        "coverage",
                        "recovered_sql_campaign",
                        "sql_binding",
                        "campaign_order",
                    )
                ),
            )
        },
    )
    write(destination / "frozen.json", manifest)
    phases = {}
    inputs = {}
    for case in cases:
        case_id = case["case_id"]
        for method in method_order(case, "context"):
            key = (case_id, method)
            result = build_nl2context(
                method,
                catalog,
                decision_runner=lambda p: admissible_selection(
                    p["candidates"]["coverage"]
                ),
            ).run({"question": case["question"]}, timeout_s=20)
            write(evidence / f"{case_id}.{method}.context.run.json", result.evidence())
            accepted = result.ok and result.data.get("model_ok", False)
            report = dict(
                context_accepted=accepted,
                errors=result.errors,
                passed=False,
                sql_status="upstream_rejected",
            )
            phases[key] = report
            if accepted:
                inputs[key] = recovered_input(result.evidence())
    for case in cases:
        case_id = case["case_id"]
        for method in method_order(case, "sql"):
            key = (case_id, method)
            if key not in inputs:
                continue
            recovered = inputs[key]
            payload, bindings = symbolic_input(recovered)
            request, actor = fixture_sql(payload, runtime)
            compiler = compile_sql_selection.run(
                dict(plan=actor.data, actor_input=payload, bindings=bindings)
            )
            assert compiler.ok and compiler.check_invariants().ok, compiler.errors
            assert any(
                e.ok and e.name == "compile_sql_selection"
                for r in compiler.walk()
                for e in r.tool_events
            )
            draft = SQLDraft.model_validate(compiler.data["bound_draft"])
            rows = execute_scoped(database, draft, recovered)
            write(
                evidence / f"{case_id}.{method}.sql.fixture.json",
                dict(
                    request=request,
                    actor=actor.evidence(),
                    compiler=compiler.evidence(),
                    draft=draft.model_dump(),
                ),
            )
            expected_action = {
                "answer": "query",
                "missing_observation": "query",
                "unresolved_series": "unresolved",
            }.get(case["expected_action"], case["expected_action"])
            metrics = dict(
                action=draft.action == expected_action,
                series={card["series_id"] for card in recovered["series_cards"]}
                == set(case["candidate_series"]),
                years=recovered["years"] == case["reference_years"],
                rows=Counter(rows)
                == Counter(r["row_id"] for r in case["expected_rows"]),
                unsupported=case["expected_action"] != "incomplete"
                or set(recovered["unsupported"]) == set(case["unresolved_measures"]),
            )
            phases[key].update(
                sql_status="fixture_executed",
                metrics=metrics,
                rows=rows,
                passed=all(metrics.values()),
                recovered=recovered,
            )
    samples = compare_timings(catalog, cases)
    write(destination / "latency-samples.json", samples)
    comparisons = []
    for case in cases:
        case_id = case["case_id"]
        by_method = {}
        for method in METHODS:
            probe_row = next(
                r for r in samples if r["case_id"] == case_id and r["method"] == method
            )
            reference_ids = set(case["candidate_series"])
            found = set(probe_row["candidate_ids"])
            by_method[method] = dict(
                **phases[(case_id, method)],
                l3=probe_row["l3"],
                scope_series=probe_row["scope_series"],
                truncated=probe_row["truncated"],
                candidate_count=len(found),
                required_ids=len(reference_ids),
                required_ids_retrieved=len(found & reference_ids),
            )
        comparisons.append(dict(case_id=case_id, methods=by_method))
    equal_work = {
        r["case_id"]
        for r in comparisons
        if all(r["methods"][m]["passed"] for m in METHODS)
    }
    assert equal_work, "No completed pairs to compare"
    summary = dict(
        live_inference_requests=0,
        sql_fixture_requests=len(inputs),
        repeats_per_case=REPEATS,
        scores={
            m: sum(r["methods"][m]["passed"] for r in comparisons) for m in METHODS
        },
        local_catalog_timing_all=elapsed_stats(samples, {c["case_id"] for c in cases}),
        local_catalog_timing_both_passed=elapsed_stats(samples, equal_work),
        cases=comparisons,
    )
    write(destination / "summary.json", summary)
    write(
        destination / "archive-checksums.json",
        {
            p.relative_to(destination).as_posix(): filehash(p)
            for p in sorted(destination.rglob("*.json"))
        },
    )
    print(json.dumps({k: v for k, v in summary.items() if k != "cases"}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    with (
        patch.object(socket.socket, "connect", deny_socket),
        patch.object(socket.socket, "connect_ex", deny_socket),
    ):
        run(args.database, args.destination)
