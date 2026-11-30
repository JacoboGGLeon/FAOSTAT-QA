"""Common NL2SQL actor over archived recovered context, without oracle cards."""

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
from .catalog_context import validate_decision
from .coverage import validate_coverage
from .golden_campaign import SQLDraft, execute_model_sql
from .ollama import LANGUAGE_MODEL
from .sql_binding import (
    SQLSelectionPlan,
    compile_sql_selection,
    selection_plan_schema,
    symbolic_input,
)

INSTRUCTIONS = """Return a JSON selection plan with action and parameter_refs. For select use query. For incomplete keep action=incomplete and include all available series and requested years, even when other measures are unsupported. For both read actions include each series_ref and each key of year_refs exactly once. For clarify or unresolved use the matching action and an empty reference list. The compiler writes the SQL and binds the references. Observation availability is determined at execution."""


def declare_generator(payload, runtime):
    return toolkit.Agent(
        "NL2SQL_recovered_context",
        runtime=runtime,
        framework=toolkit.framework("native"),
        instructions=INSTRUCTIONS,
        contract={"output_schema": selection_plan_schema(payload)},
    )


def filehash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def recovered_input(run):
    if not run.get("ok") or not run["data"].get("model_ok"):
        raise ValueError("Recovered context was not accepted")
    data = run["data"]
    packet = data["packet"]
    decision = validate_decision(data["question"], data["decision"], packet["mapping"])
    validate_coverage(decision, packet["payload"]["coverage"])
    aliases = (
        decision.ambiguity_ids
        if decision.action == "clarify"
        else decision.selected_ids
    )
    keys = {packet["mapping"][alias] for alias in aliases}
    cards = [
        {k: card[k] for k in ("series_id", "area", "element", "unit", "source")}
        for card in data["retrieval_evidence"]["candidates"]
        if card["series_id"] in keys
    ]
    if {c["series_id"] for c in cards} != keys:
        raise ValueError("Recovered metadata missing")
    return dict(
        question=data["question"],
        resolution=decision.action,
        years=decision.years,
        unsupported=decision.unsupported,
        series_cards=sorted(cards, key=lambda c: c["series_id"]),
    )


def input_hash(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def message_size(payload):
    system = (
        INSTRUCTIONS
        + "\nReturn a JSON object satisfying this JSON Schema: "
        + json.dumps(selection_plan_schema(payload))
    )
    return len(
        json.dumps(
            [
                dict(role="system", content=system),
                dict(role="user", content=json.dumps(payload, indent=2)),
            ]
        ).encode()
    )


def execute_scoped(database, draft, payload):
    """Strict action/parameter scope, read-only SQL, and returned-row membership."""
    expected_action = {
        "select": "query",
        "clarify": "clarify",
        "unresolved": "unresolved",
        "incomplete": "incomplete",
    }[payload["resolution"]]
    if draft.action != expected_action:
        raise ValueError("SQL action contradicts recovered resolution")
    if expected_action in {"clarify", "unresolved"}:
        if draft.sql.strip() or draft.parameters:
            raise ValueError("Abstention must not execute SQL")
        return []
    keys = {c["series_id"] for c in payload["series_cards"]}
    years = set(payload["years"])
    if not keys or not years or not draft.sql.strip():
        raise ValueError("Query requires recovered identities, years and SQL")
    parameter_scope = {
        int(p) if isinstance(p, str) and p.isdecimal() and int(p) in years else p
        for p in draft.parameters
    }
    if parameter_scope != keys | years:
        raise ValueError(
            "SQL bound filters must exactly cover recovered identities and years"
        )
    rows = execute_model_sql(database, draft)
    with closing(
        sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        for row_id in rows:
            row = db.execute(
                "SELECT series_id,year FROM observations WHERE row_id=?", (row_id,)
            ).fetchone()
            if row is None or row[0] not in keys or row[1] not in years:
                raise ValueError("SQL returned a row outside recovered context")
        # Check observed coverage independently of the model SQL and golden cases.
        authorized = [
            r[0]
            for r in db.execute(
                "SELECT row_id FROM observations WHERE series_id IN ("
                + ",".join("?" for _ in keys)
                + ") AND year IN ("
                + ",".join("?" for _ in years)
                + ")",
                (*sorted(keys), *sorted(years)),
            )
        ]
        if Counter(rows) != Counter(authorized):
            raise ValueError(
                "SQL omits or duplicates observations within recovered scope"
            )
    return rows


def prepare_inputs(
    reference, database, context_root, *, record_rejections=False, max_input_bytes=3300
):
    context_root = Path(context_root)
    frozen = json.loads((context_root / "frozen.json").read_text())
    if (
        filehash(reference) != frozen["reference_sha256"]
        or filehash(database) != frozen["source_sha256"]
    ):
        raise ValueError("Reference/source differs from archived recovery")
    checks = json.loads((context_root / "checksums.json").read_text())
    inputs = []
    for case in json.loads(Path(reference).read_text())["cases"]:
        for method in method_order(case, "sql"):
            name = f"evidence/{case['case_id']}.{method}.run.json"
            path = context_root / name
            context_hash = filehash(path)
            if context_hash != checks[name]:
                raise ValueError("Archived context checksum mismatch")
            trace = json.loads(path.read_text())
            if record_rejections and (
                not trace.get("ok") or not trace["data"].get("model_ok")
            ):
                if trace["meta"]["input"]["question"] != case["question"]:
                    raise ValueError("Question differs from archived recovery")
                inputs.append(
                    dict(
                        case_id=case["case_id"],
                        method=method,
                        context_sha256=context_hash,
                        upstream_rejected=True,
                        upstream_errors=trace.get("errors", []),
                        upstream_validation_errors=trace["data"].get(
                            "validation_errors", []
                        ),
                    )
                )
                continue
            payload = recovered_input(trace)
            if payload["question"] != case["question"]:
                raise ValueError("Question differs from archived recovery")
            recovered_context = payload
            payload, bindings = symbolic_input(recovered_context)
            if max_input_bytes is not None and message_size(payload) > max_input_bytes:
                raise ValueError("SQL input exceeds frozen budget")
            inputs.append(
                dict(
                    case_id=case["case_id"],
                    method=method,
                    payload=payload,
                    actor_schema=selection_plan_schema(payload),
                    recovered_context=recovered_context,
                    bindings=bindings,
                    context_sha256=context_hash,
                    input_sha256=input_hash(payload),
                )
            )
    if len(inputs) != 20:
        raise ValueError("Expected ten cases times two methods")
    return inputs


def run_recovered_sql_campaign(
    reference,
    database,
    context_root,
    destination,
    *,
    record_rejections=False,
    max_input_bytes=3300,
):
    if toolkit.__version__ != "2.1.9":
        raise ValueError("SDK 2.1.9 required")
    inputs = prepare_inputs(
        reference,
        database,
        context_root,
        record_rejections=record_rejections,
        max_input_bytes=max_input_bytes,
    )
    request_cap = sum(not entry.get("upstream_rejected") for entry in inputs)
    root = Path(destination)
    root.mkdir(parents=True, exist_ok=False)
    (root / "evidence").mkdir()
    profile = json.loads(Path("configs/ollama.adapter.verified.json").read_text())
    digest = profile["digest"]
    if request_cap:
        with urlopen("http://127.0.0.1:11434/api/tags", timeout=10) as response:
            inventory = json.load(response)
        actual = next(
            m["digest"] for m in inventory["models"] if m["name"] == LANGUAGE_MODEL
        )
        if digest != actual:
            raise ValueError("Pinned model changed")
    runtime = toolkit.runtime(
        provider="ollama-runtime",
        model=LANGUAGE_MODEL,
        endpoint=profile["endpoint"],
        timeout_s=150,
        max_retries=0,
        max_turns=1,
        max_tool_calls=1,
        max_tokens=512,
        max_concurrency=1,
    )

    frozen = dict(
        composition="recovered-context-sql-v3-compiled-selection",
        sdk=toolkit.__version__,
        model=LANGUAGE_MODEL,
        digest=digest,
        runtime=runtime.model_dump(),
        request_cap=request_cap,
        record_rejections=record_rejections,
        input_budget_bytes=max_input_bytes,
        instructions=INSTRUCTIONS,
        schema_template=SQLSelectionPlan.model_json_schema(),
        binding_implementation_sha256=filehash(
            Path(__file__).with_name("sql_binding.py")
        ),
        reference_sha256=filehash(reference),
        source_sha256=filehash(database),
        parent_context_frozen_sha256=filehash(Path(context_root) / "frozen.json"),
        generator_implementation_sha256=filehash(__file__),
        inputs=inputs,
        scope="Common V3 actor over accepted archived contexts. Recorded upstream rejections receive no SQL call and count as failed cases.",
    )
    (root / "frozen.json").write_text(json.dumps(frozen, indent=2), encoding="utf-8")
    cases = {c["case_id"]: c for c in json.loads(Path(reference).read_text())["cases"]}
    reports = []
    with metered_transport(root, cap=request_cap, max_message_bytes=max_input_bytes):
        for entry in inputs:
            if entry.get("upstream_rejected"):
                report = dict(
                    case_id=entry["case_id"],
                    method=entry["method"],
                    passed=False,
                    sql_status="upstream_rejected",
                    elapsed_ms=None,
                    model_ok=None,
                    context_sha256=entry["context_sha256"],
                    upstream_errors=entry["upstream_errors"],
                    upstream_validation_errors=entry["upstream_validation_errors"],
                )
            else:
                name = f"{entry['case_id']}.{entry['method']}"
                payload = entry["payload"]
                started = time.perf_counter()
                result = declare_generator(payload, runtime).run(payload, timeout_s=150)
                (root / "evidence" / f"{name}.run.json").write_text(
                    json.dumps(result.evidence(), indent=2), encoding="utf-8"
                )
                report = dict(
                    case_id=entry["case_id"],
                    method=entry["method"],
                    passed=False,
                    model_ok=result.ok,
                    sql_status="attempted",
                    input_sha256=entry["input_sha256"],
                )
                try:
                    if not result.ok:
                        raise ValueError("SQL actor failed; raw evidence retained")
                    plan = SQLSelectionPlan.model_validate(result.data)
                    report["plan"] = plan.model_dump()
                    compiled = compile_sql_selection.run(
                        {
                            "plan": plan.model_dump(),
                            "actor_input": payload,
                            "bindings": entry["bindings"],
                        }
                    )
                    (root / "evidence" / f"{name}.compiler.run.json").write_text(
                        json.dumps(compiled.evidence(), indent=2), encoding="utf-8"
                    )
                    if not compiled.ok:
                        raise ValueError(
                            "SQL compiler Tool rejected the selection plan"
                        )
                    draft = SQLDraft.model_validate(compiled.data["bound_draft"])
                    report["draft"] = draft.model_dump()
                    observed = execute_scoped(
                        database, draft, entry["recovered_context"]
                    )
                    case = cases[entry["case_id"]]
                    expected_action = {
                        "answer": "query",
                        "missing_observation": "query",
                        "unresolved_series": "unresolved",
                        "clarify": "clarify",
                        "incomplete": "incomplete",
                    }[case["expected_action"]]
                    metrics = dict(
                        action_exact=draft.action == expected_action,
                        rows_exact=Counter(observed)
                        == Counter(r["row_id"] for r in case["expected_rows"]),
                        scope_valid=True,
                    )
                    report.update(
                        passed=all(metrics.values()), metrics=metrics, row_ids=observed
                    )
                except Exception as exc:
                    report["error"] = str(exc)
                report["elapsed_ms"] = (time.perf_counter() - started) * 1000
            reports.append(report)
            (root / "results.json").write_text(
                json.dumps(reports, indent=2), encoding="utf-8"
            )
    attempts = 0
    if (root / "budget.sqlite").exists():
        with closing(sqlite3.connect(root / "budget.sqlite")) as db:
            attempts = db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
    pairs = [
        (first, second)
        for first, second in zip(inputs[::2], inputs[1::2])
        if "input_sha256" in first and "input_sha256" in second
    ]
    summary = dict(
        attempts=attempts,
        results=len(reports),
        flat_passed=sum(r["passed"] for r in reports if r["method"] == "flat"),
        hkb_passed=sum(r["passed"] for r in reports if r["method"] == "hkb"),
        identical_input_pairs=sum(
            a["input_sha256"] == b["input_sha256"] for a, b in pairs
        ),
        eligible_pairs=len(pairs),
        upstream_rejections=len(inputs) - request_cap,
        new_recovery_calls=0,
    )
    (root / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (root / "checksums.json").write_text(
        json.dumps(
            {p.relative_to(root).as_posix(): filehash(p) for p in root.rglob("*.json")},
            indent=2,
        ),
        encoding="utf-8",
    )
    return summary
