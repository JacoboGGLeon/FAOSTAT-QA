import copy
import json
import sqlite3
from pathlib import Path

import pytest

from faostat_qa.golden_campaign import SQLDraft
from faostat_qa.recovered_sql_campaign import (
    execute_scoped,
    message_size,
    recovered_input,
)


def test_recovered_projection_has_no_oracle_or_run_state():
    root = (
        Path(__file__).resolve().parents[1]
        / "docs/evidence/tool-first-v5-live-001/evidence"
    )
    flat = json.loads((root / "multi-country.flat.run.json").read_text())
    hkb = json.loads((root / "multi-country.hkb.run.json").read_text())
    poisoned = copy.deepcopy(flat)
    poisoned["data"]["expected_rows"] = ["SECRET_GOLD"]
    poisoned["data"]["retrieval_evidence"]["candidates"][0]["value"] = "SECRET_VALUE"
    payload = recovered_input(poisoned)
    assert payload == recovered_input(flat) == recovered_input(hkb)
    assert "SECRET" not in json.dumps(payload)
    assert set(payload) == {
        "question",
        "resolution",
        "years",
        "unsupported",
        "series_cards",
    }
    from faostat_qa.sql_binding import symbolic_input

    actor_input, bindings = symbolic_input(payload)
    assert all(
        c["series_id"] not in json.dumps(actor_input) for c in payload["series_cards"]
    )
    assert message_size(actor_input) <= 3300
    assert set(bindings) == {"s0", "s1", "y0"}
    flat["data"]["model_ok"] = False
    with pytest.raises(ValueError):
        recovered_input(flat)


@pytest.fixture
def sql_source(tmp_path):
    path = tmp_path / "source.sqlite"
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE observations(row_id TEXT,series_id TEXT,year INTEGER,value TEXT)"
        )
        db.executemany(
            "INSERT INTO observations VALUES (?,?,?,?)",
            [("r1", "s1", 2020, "1"), ("r2", "s2", 2020, "2")],
        )
    return path


def payload(resolution="select", years=None):
    return dict(
        resolution=resolution,
        years=years or [2020],
        series_cards=[dict(series_id="s1")],
    )


def test_common_sql_executes_available_and_missing_years(sql_source):
    draft = SQLDraft(
        action="query",
        sql="SELECT row_id FROM observations WHERE series_id=? AND year=?",
        parameters=["s1", 2020],
    )
    assert execute_scoped(sql_source, draft, payload()) == ["r1"]
    draft.parameters = ["s1", "2020"]
    assert execute_scoped(sql_source, draft, payload()) == ["r1"]
    draft.parameters = ["s1", 1800]
    assert execute_scoped(sql_source, draft, payload(years=[1800])) == []
    draft.action = "incomplete"
    assert execute_scoped(sql_source, draft, payload("incomplete", [1800])) == []


@pytest.mark.parametrize(
    "sql,parameters",
    [
        ("SELECT row_id FROM observations WHERE series_id=? OR year=?", ["s1", 2020]),
        ("SELECT row_id FROM observations WHERE series_id=? AND year=?", ["s2", 2020]),
        ("DELETE FROM observations WHERE series_id=? AND year=?", ["s1", 2020]),
        ("SELECT value FROM observations WHERE series_id=? AND year=?", ["s1", 2020]),
    ],
)
def test_sql_scope_and_read_only_rejections(sql_source, sql, parameters):
    with pytest.raises((ValueError, sqlite3.DatabaseError)):
        execute_scoped(
            sql_source,
            SQLDraft(action="query", sql=sql, parameters=parameters),
            payload(),
        )


def test_clarification_cannot_execute_sql(sql_source):
    assert (
        execute_scoped(
            sql_source,
            SQLDraft(action="clarify", sql="", parameters=[]),
            payload("clarify"),
        )
        == []
    )
    with pytest.raises(ValueError):
        execute_scoped(
            sql_source,
            SQLDraft(
                action="clarify", sql="SELECT row_id FROM observations", parameters=[]
            ),
            payload("clarify"),
        )


@pytest.mark.parametrize("record_rejections", [False, True])
def test_recovered_sql_cli_forwards_without_inference(
    monkeypatch, capsys, record_rejections
):
    import sys

    import faostat_qa.recovered_sql_campaign as campaign
    from faostat_qa.cli import main

    calls = []
    monkeypatch.setattr(
        campaign,
        "run_recovered_sql_campaign",
        lambda *args, **kwargs: calls.append((args, kwargs)) or {"attempts": 20},
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "faostat-qa",
            "recovered-sql-campaign",
            "gold",
            "source",
            "contexts",
            "new-dir",
            *(["--record-rejections"] if record_rejections else []),
        ],
    )
    main()
    assert calls == [
        (
            (Path("gold"), Path("source"), Path("contexts"), Path("new-dir")),
            {"record_rejections": record_rejections},
        )
    ]
    assert "20" in capsys.readouterr().out


@pytest.mark.parametrize(
    "refs", [["s0"], ["s0", "y0", "y0"], ["changed-id", "y0"], ["s0", "y9"]]
)
def test_symbolic_binding_rejects_missing_duplicate_and_unknown_refs(refs):
    from faostat_qa.sql_binding import bind_template, symbolic_input

    actor, bindings = symbolic_input(payload())
    with pytest.raises(ValueError):
        bind_template(
            dict(
                action="query",
                sql="SELECT row_id FROM observations WHERE series_id=? AND year=?",
                parameter_refs=refs,
            ),
            actor,
            bindings,
        )


def test_symbolic_binding_tool_preserves_native_ids_and_full_year_coverage(sql_source):
    from faostat_qa.sql_binding import bind_sql_parameters, symbolic_input

    actor, bindings = symbolic_input(payload(years=[2019, 2020]))
    template = dict(
        action="query",
        sql="SELECT row_id FROM observations WHERE year IN (?,?) AND series_id=?",
        parameter_refs=["y0", "y1", "s0"],
    )
    result = bind_sql_parameters.run(
        dict(template=template, actor_input=actor, bindings=bindings)
    )
    assert result.ok and result.check_invariants().ok
    assert any(
        e.name == "bind_sql_parameters" and e.ok
        for r in result.walk()
        for e in r.tool_events
    )
    draft = SQLDraft.model_validate(result.data["bound_draft"])
    assert draft.parameters == [2019, 2020, "s1"]
    assert execute_scoped(sql_source, draft, payload(years=[2019, 2020])) == ["r1"]


def test_scope_check_rejects_omitted_measure_even_if_all_parameters_present(sql_source):
    recovered = payload()
    recovered["series_cards"].append(dict(series_id="s2"))
    draft = SQLDraft(
        action="query",
        sql="SELECT row_id FROM observations WHERE series_id=? AND ? IS NOT NULL AND year=?",
        parameters=["s1", "s2", 2020],
    )
    with pytest.raises(ValueError, match="omits or duplicates"):
        execute_scoped(sql_source, draft, recovered)


@pytest.mark.parametrize(
    "resolution,action", [("select", "query"), ("incomplete", "incomplete")]
)
@pytest.mark.parametrize("compliant", [True, False])
def test_actual_sql_actor_wire_hides_native_ids_and_checks_reference_coverage(
    monkeypatch, compliant, resolution, action
):
    pytest.importorskip("openai")
    import agentic_systems as toolkit
    import httpx

    from faostat_qa.ollama import LANGUAGE_MODEL
    from faostat_qa.recovered_sql_campaign import declare_generator
    from faostat_qa.sql_binding import symbolic_input

    recovered = payload(resolution=resolution, years=[2019, 2020])
    recovered["series_cards"][0]["series_id"] = "NATIVE_ID_NEVER_IN_PROMPT"
    actor, _ = symbolic_input(recovered)
    requests = []

    def respond(transport, request):
        body = json.loads(request.content)
        requests.append(body)
        assert "NATIVE_ID_NEVER_IN_PROMPT" not in json.dumps(body)
        assert len(json.dumps(body["messages"]).encode()) <= 3300
        assert "parameter_refs" in body["messages"][0]["content"]
        content = dict(
            action=action,
            parameter_refs=["s0", "y0", "y1"] if compliant else ["s0", "y0"],
        )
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
                        message=dict(role="assistant", content=json.dumps(content)),
                        finish_reason="stop",
                    )
                ],
                usage=dict(prompt_tokens=1, completion_tokens=1, total_tokens=2),
            ),
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    runtime = toolkit.runtime(
        provider="ollama-runtime",
        model=LANGUAGE_MODEL,
        endpoint="http://127.0.0.1:11434/v1",
        max_retries=0,
        max_turns=1,
        max_tokens=512,
    )
    result = declare_generator(actor, runtime).run(actor, timeout_s=20)
    assert result.ok is compliant and len(requests) == 1
    if not compliant:
        assert "output_schema_mismatch" in json.dumps(result.evidence())


@pytest.mark.parametrize(
    "resolution,series_ids,refs,expected_rows",
    [
        ("select", ["s1", "s2"], ["y0", "s1", "s0"], {"r1", "r2"}),
        ("incomplete", ["s1"], ["y0", "s0"], {"r1"}),
        ("clarify", ["s1", "s2"], [], set()),
    ],
)
def test_compile_sql_preserves_recovered_evidence(
    sql_source, resolution, series_ids, refs, expected_rows
):
    from faostat_qa.sql_binding import compile_sql_selection, symbolic_input

    recovered = payload(resolution)
    recovered["series_cards"] = [dict(series_id=key) for key in series_ids]
    actor, bindings = symbolic_input(recovered)
    action = "query" if resolution == "select" else resolution
    result = compile_sql_selection.run(
        dict(
            plan=dict(action=action, parameter_refs=refs),
            actor_input=actor,
            bindings=bindings,
        )
    )
    assert result.ok and result.check_invariants().ok
    assert any(
        e.name == "compile_sql_selection" and e.ok
        for r in result.walk()
        for e in r.tool_events
    )
    draft = SQLDraft.model_validate(result.data["bound_draft"])
    assert draft.action == action
    assert draft.sql.count("?") == len(draft.parameters) == len(refs)
    assert bool(draft.sql) == bool(refs)
    assert set(execute_scoped(sql_source, draft, recovered)) == expected_rows


def test_compiler_rejects_missing_measure_reference():
    from faostat_qa.sql_binding import compile_sql_selection, symbolic_input

    recovered = payload()
    recovered["series_cards"].append(dict(series_id="s2"))
    actor, bindings = symbolic_input(recovered)
    result = compile_sql_selection.run(
        dict(
            plan=dict(action="query", parameter_refs=["s0", "y0"]),
            actor_input=actor,
            bindings=bindings,
        )
    )
    assert not result.ok
    assert "every recovered series and year exactly once" in json.dumps(
        result.evidence()
    )


def test_upstream_rejections_keep_their_slot_and_consume_no_sql_attempt(tmp_path):
    from faostat_qa.recovered_sql_campaign import (
        filehash,
        prepare_inputs,
        run_recovered_sql_campaign,
    )

    # Use a real graph rejection to exercise the archived RunResult contract.
    archive = (
        Path(__file__).resolve().parents[1]
        / "docs/evidence/rice-expanded-v1-offline-001"
    )
    rejected = archive / "evidence/brazil-three-tables.hkb.context.run.json"
    trace = json.loads(rejected.read_text())
    question = trace["meta"]["input"]["question"]
    database = tmp_path / "source.sqlite"
    database.touch()
    reference = tmp_path / "reference.json"
    cases = [
        dict(case_id=f"case-{i}", question=question, sql_order=["hkb", "flat"])
        for i in range(10)
    ]
    reference.write_text(json.dumps({"cases": cases}))
    context = tmp_path / "context"
    (context / "evidence").mkdir(parents=True)
    (context / "frozen.json").write_text(
        json.dumps(
            {
                "reference_sha256": filehash(reference),
                "source_sha256": filehash(database),
            }
        )
    )
    paths = [
        context / "evidence" / f"{case['case_id']}.{method}.run.json"
        for case in cases
        for method in case["sql_order"]
    ]
    for path in paths:
        path.write_bytes(rejected.read_bytes())
    (context / "checksums.json").write_text(
        json.dumps(
            {path.relative_to(context).as_posix(): filehash(path) for path in paths}
        )
    )
    with pytest.raises(ValueError, match="Recovered context was not accepted"):
        prepare_inputs(reference, database, context)
    entries = prepare_inputs(reference, database, context, record_rejections=True)
    assert len(entries) == 20 and entries[0]["method"] == "hkb"
    assert all(
        entry["upstream_rejected"] and "payload" not in entry for entry in entries
    )
    # Test suite socket guard also proves that the runner skips Ollama inventory here.
    destination = tmp_path / "sql"
    summary = run_recovered_sql_campaign(
        reference, database, context, destination, record_rejections=True
    )
    assert summary["attempts"] == summary["flat_passed"] == summary["hkb_passed"] == 0
    assert summary["results"] == summary["upstream_rejections"] == 20
    results = json.loads((destination / "results.json").read_text())
    assert all(
        r["sql_status"] == "upstream_rejected" and r["elapsed_ms"] is None
        for r in results
    )
    assert not list((destination / "evidence").iterdir())

    paths[0].write_text("{}")
    with pytest.raises(ValueError, match="checksum"):
        prepare_inputs(reference, database, context, record_rejections=True)
