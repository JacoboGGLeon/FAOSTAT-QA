"""Run real retrieval graphs and the V3 SQL actor with an offline transport fixture."""

import argparse
import json
import socket
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import agentic_systems as toolkit
import httpx

from faostat_qa.catalog_context import Catalog, build_catalog, build_nl2context
from faostat_qa.coverage import admissible_selection
from faostat_qa.golden_campaign import SQLDraft
from faostat_qa.ollama import LANGUAGE_MODEL
from faostat_qa.recovered_sql_campaign import (
    declare_generator,
    execute_scoped,
    filehash,
    input_hash,
    prepare_inputs,
    selection_plan_schema,
)
from faostat_qa.sql_binding import compile_sql_selection

ROOT = Path(__file__).resolve().parent
SOURCE = Path("runs/ground-truth-004/source.sqlite")
REFERENCE = ROOT / "golden.json"


def write(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def no_socket(*_args, **_kwargs):
    raise AssertionError("Network calls are disabled during offline validation")


def run(destination):
    if toolkit.__version__ != "2.1.9":
        raise ValueError("Agentic Systems 2.1.9 required")
    reference = json.loads(REFERENCE.read_text())
    if filehash(SOURCE) != reference["source_sha256"]:
        raise ValueError("Source differs from frozen benchmark")
    destination.mkdir(parents=True, exist_ok=False)
    evidence = destination / "evidence"
    evidence.mkdir()
    catalog = Catalog(build_catalog(SOURCE, destination / "catalog.sqlite"))
    manifest = dict(
        profile="rice-routing-v1-offline",
        sdk=toolkit.__version__,
        source_sha256=filehash(SOURCE),
        reference_sha256=filehash(REFERENCE),
        catalog_sha256=filehash(catalog.path),
        candidate_cap=catalog.max_candidates,
        message_byte_cap=3300,
        code_sha256={
            p.name: filehash(p)
            for p in (
                Path(__file__),
                *(
                    Path("src/faostat_qa") / f"{name}.py"
                    for name in (
                        "catalog_context",
                        "coverage",
                        "recovered_sql_campaign",
                        "sql_binding",
                    )
                ),
            )
        },
        live_inference_requests=0,
    )
    write(destination / "frozen.json", manifest)
    checksums = {}
    cases = {case["case_id"]: case for case in reference["cases"]}
    for case_id, case in cases.items():
        for method in ("flat", "hkb"):
            graph = build_nl2context(
                method,
                catalog,
                decision_runner=lambda payload: admissible_selection(
                    payload["candidates"]["coverage"]
                ),
            )
            result = graph.run({"question": case["question"]}, timeout_s=20)
            path = evidence / f"{case_id}.{method}.run.json"
            write(path, result.evidence())
            checksums[path.relative_to(destination).as_posix()] = filehash(path)
    write(destination / "checksums.json", checksums)

    # Use the production campaign projection and same V3 actor declaration for both methods.
    inputs = prepare_inputs(REFERENCE, SOURCE, destination)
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
    reports = []
    for entry in inputs:
        case_id, method = entry["case_id"], entry["method"]
        case = cases[case_id]
        payload = entry["payload"]
        run_data = json.loads((evidence / f"{case_id}.{method}.run.json").read_text())[
            "data"
        ]
        schema = selection_plan_schema(payload)
        fixture_plan = {
            "action": schema["properties"]["action"]["enum"][0],
            "parameter_refs": schema["properties"]["parameter_refs"]["items"].get(
                "enum", []
            ),
        }
        requests = []

        def respond(_transport, request):
            body = json.loads(request.content)
            if str(request.url) != "http://127.0.0.1:11434/v1/chat/completions":
                raise AssertionError("Unexpected fixture endpoint")
            if body["model"] != LANGUAGE_MODEL or any(
                card["series_id"] in request.content.decode()
                for card in entry["recovered_context"]["series_cards"]
            ):
                raise AssertionError(
                    "Unexpected model or native series ID in actor request"
                )
            requests.append(body)
            return httpx.Response(
                200,
                json=dict(
                    id="offline",
                    object="chat.completion",
                    created=0,
                    model=body["model"],
                    choices=[
                        dict(
                            index=0,
                            message=dict(
                                role="assistant", content=json.dumps(fixture_plan)
                            ),
                            finish_reason="stop",
                        )
                    ],
                    usage=dict(prompt_tokens=1, completion_tokens=1, total_tokens=2),
                ),
            )

        with patch.object(httpx.HTTPTransport, "handle_request", respond):
            actor = declare_generator(payload, runtime).run(payload, timeout_s=20)
        if not actor.ok or len(requests) != 1:
            raise AssertionError(actor.evidence())
        compiler = compile_sql_selection.run(
            dict(
                plan=actor.data,
                actor_input=payload,
                bindings=entry["bindings"],
            )
        )
        if not compiler.ok or not compiler.check_invariants().ok:
            raise AssertionError(compiler.evidence())
        assert any(
            e.ok and e.name == "compile_sql_selection"
            for r in compiler.walk()
            for e in r.tool_events
        )
        draft = SQLDraft.model_validate(compiler.data["bound_draft"])
        observed = execute_scoped(SOURCE, draft, entry["recovered_context"])
        actual_bytes = len(json.dumps(requests[0]["messages"]).encode())
        assert actual_bytes <= 3300
        action = {"answer": "query", "missing_observation": "query"}.get(
            case["expected_action"], case["expected_action"]
        )
        recovered = {c["series_id"] for c in entry["recovered_context"]["series_cards"]}
        expected_ids = set(case["candidate_series"])
        retrieved = run_data["retrieval_evidence"]
        metrics = dict(
            series_exact=recovered == expected_ids,
            years_exact=entry["recovered_context"]["years"] == case["reference_years"],
            action_exact=draft.action == action,
            rows_exact=Counter(observed)
            == Counter(r["row_id"] for r in case["expected_rows"]),
        )
        report = dict(
            case_id=case_id,
            method=method,
            passed=all(metrics.values()),
            metrics=metrics,
            l3=run_data.get("context_selection"),
            search_scope_rows=retrieved["examined"],
            search_trace=retrieved["query_trace"],
            candidate_tables=sorted({c["table_code"] for c in retrieved["candidates"]}),
            missing_series=sorted(expected_ids - recovered),
            recovered_context=entry["recovered_context"],
            recovered_sha256=entry["context_sha256"],
            actor_input_sha256=entry["input_sha256"],
            actor_request_sha256=input_hash(requests[0]),
            input_bytes=actual_bytes,
            fixture_plan=actor.data,
            compiled_draft=draft.model_dump(),
            observed_row_ids=observed,
        )
        reports.append(report)
        write(
            evidence / f"{case_id}.{method}.sql.fixture.json",
            {
                "request": requests[0],
                "actor": actor.evidence(),
                "compiler": compiler.evidence(),
            },
        )
    pairs = [
        dict(
            case_id=flat["case_id"],
            flat=flat["passed"],
            hkb=hkb["passed"],
            different_sql_inputs=flat["actor_input_sha256"]
            != hkb["actor_input_sha256"],
        )
        for flat, hkb in zip(reports[::2], reports[1::2])
    ]
    summary = dict(
        flat_passed=sum(r["flat"] for r in pairs),
        hkb_passed=sum(r["hkb"] for r in pairs),
        different_sql_input_pairs=sum(r["different_sql_inputs"] for r in pairs),
        different_outcome_pairs=sum(r["flat"] != r["hkb"] for r in pairs),
        live_inference_requests=0,
        mocked_sql_actor_requests=len(reports),
        pairs=pairs,
        runs=reports,
    )
    write(destination / "summary.json", summary)
    write(
        destination / "archive-checksums.json",
        {
            p.relative_to(destination).as_posix(): filehash(p)
            for p in sorted(destination.rglob("*.json"))
        },
    )
    return {key: value for key, value in summary.items() if key != "runs"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    with (
        patch.object(socket.socket, "connect", no_socket),
        patch.object(socket.socket, "connect_ex", no_socket),
    ):
        print(json.dumps(run(parser.parse_args().destination), indent=2))
