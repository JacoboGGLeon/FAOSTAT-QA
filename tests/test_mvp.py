import sqlite3

import pytest

from faostat_qa.application import build_system
from faostat_qa.cli import compare
from faostat_qa.contracts import Observation, SQLPlan
from faostat_qa.evaluation import build_eval, score
from faostat_qa.fixtures import synthetic_fixture
from faostat_qa.ollama import OllamaEmbeddings, declare_language_agent
from faostat_qa.retrieval import FlatRetriever, HKBRetriever
from faostat_qa.store import SQLiteObservationStore, build_sql, create_database


@pytest.fixture
def fixture(tmp_path):
    path = tmp_path / "test.sqlite"
    cards, rows, case = synthetic_fixture(path)
    return path, cards, rows, case


def test_same_series_sql_and_rows(fixture):
    path, _cards, _rows, case = fixture
    report = compare(path, case)
    assert all(
        result["metrics"]["passed"] and result["eval_ok"]
        for result in report["results"].values()
    )
    flat, hkb = (report["results"][name] for name in ("flat", "hkb"))
    assert flat["evidence"]["data"]["sql_plan"] == hkb["evidence"]["data"]["sql_plan"]
    assert (
        flat["metrics"]["candidates_examined"] > hkb["metrics"]["candidates_examined"]
    )


@pytest.mark.parametrize("kind", [FlatRetriever, HKBRetriever])
def test_omitted_identity_is_pending_not_absent(fixture, kind):
    path, cards, _rows, case = fixture
    store = SQLiteObservationStore(path)
    result = build_system(
        kind(tuple(c for c in cards if c.series_key != "rice-fao")), store
    ).run({"question": case.question, "query": case.query.model_dump()})
    assert result.ok and result.data["answer_status"] == "incomplete"
    assert (
        result.data["answer"]["pending_identities"][0]["status"] == "unresolved_series"
    )
    assert result.data["answer"]["missing_observations"] == []
    assert not score(result, case)["passed"]


def test_verified_identity_missing_year(fixture):
    path, cards, _rows, case = fixture
    store = SQLiteObservationStore(path)
    query = case.query.model_copy(update={"years": (2006,)})
    result = build_system(FlatRetriever(cards), store).run(
        {"question": "missing year", "query": query.model_dump()}
    )
    assert result.ok and result.data["answer_status"] == "incomplete"
    assert not result.data["answer"]["pending_identities"]
    assert len(result.data["answer"]["missing_observations"]) == 1


def test_source_ambiguity(fixture):
    _, cards, _, case = fixture
    measure = case.query.measures[0].model_copy(update={"source_code": None})
    result = FlatRetriever(cards).retrieve(
        case.query.model_copy(update={"measures": (measure,)})
    )
    assert result.selections[0].status == "ambiguous_series"
    assert len(result.selections[0].candidates) == 2


def test_store_read_only_and_parameterization(fixture):
    path, _, _, _ = fixture
    store = SQLiteObservationStore(path)
    with pytest.raises(sqlite3.OperationalError):
        store.execute(SQLPlan(sql="DELETE FROM observations", parameters=()), (), ())
    keys = ("x'); DROP TABLE observations; --",)
    assert not store.execute(build_sql(keys, (2005,)), keys, (2005,)).rows


def test_eval_rejects_snapshot_mismatch(fixture):
    path, cards, _, case = fixture
    store = SQLiteObservationStore(path)
    with pytest.raises(ValueError, match="snapshot"):
        build_eval(build_system(FlatRetriever(cards), store), case, "other")


def test_conflict_retained(fixture, tmp_path):
    _, cards, rows, case = fixture
    other = rows[0].model_copy(update={"observation_id": "conflict", "value": "9.0"})
    path = tmp_path / "conflict.sqlite"
    create_database(path, "synthetic-v1", cards, (*rows, other))
    result = build_system(FlatRetriever(cards), SQLiteObservationStore(path)).run(
        {"question": case.question, "query": case.query.model_dump()}
    )
    assert result.ok and result.data["answer_status"] == "incomplete"
    assert len(result.data["answer"]["observations"]) == 2
    assert len(result.data["answer"]["conflict_periods"]) == 1


def test_ollama_declares_without_inference():
    agent = declare_language_agent()
    assert agent.runtime.model == "qwen3:4b-instruct-2507-q4_K_M"
    assert agent.runtime.provider == "ollama-runtime"
    with pytest.raises(ValueError):
        declare_language_agent("qwen3.5:cloud")


def test_embedding_cap_survives_client_recreation(tmp_path, monkeypatch):
    path = tmp_path / "budget.sqlite"

    def transport(self, route, payload=None):
        if route == "/api/tags":
            return {"models": [{"name": "embed:local", "digest": "pinned"}]}
        return {"embeddings": [[0.1, 0.2]]}

    monkeypatch.setattr(OllamaEmbeddings, "_request", transport)
    client = OllamaEmbeddings("embed:local", "pinned", path, max_requests=1)
    assert client.embed(["rice"]) == [[0.1, 0.2]]
    with pytest.raises(RuntimeError):
        OllamaEmbeddings("embed:local", "pinned", path, max_requests=1).embed(["rice"])
    with pytest.raises(ValueError):
        OllamaEmbeddings("embed:local", "pinned", path, max_requests=2)


def test_actual_tool_events_and_lineage(fixture):
    path, cards, _, case = fixture
    result = build_system(FlatRetriever(cards), SQLiteObservationStore(path)).run(
        {"question": case.question, "query": case.query.model_dump()}, timeout_s=20
    )
    names = {
        event.name for run in result.walk() for event in run.tool_events if event.ok
    }
    assert {"retrieve", "construct_sql", "execute", "answer"} <= names
    assert all(run.check_invariants().ok for run in result.walk())
    assert result.evidence() == result.to_dict()


def test_finite_value_contract():
    with pytest.raises(ValueError):
        Observation(
            observation_id="x",
            series_key="x",
            year=2005,
            value="NaN",
            provenance=({"fixture": "synthetic"},),
        )


def test_embedding_failure_consumes_attempt(tmp_path, monkeypatch):
    def broken(*args, **kwargs):
        raise OSError("controlled transport failure")

    monkeypatch.setattr(OllamaEmbeddings, "_request", broken)
    path = tmp_path / "failed-budget.sqlite"
    client = OllamaEmbeddings("embed:local", "pinned", path, max_requests=1)
    with pytest.raises(OSError):
        client.embed(["rice"])
    with pytest.raises(RuntimeError):
        client.embed(["rice"])


def test_import_refuses_invalid_hashes(tmp_path):
    import json

    from faostat_qa.corpus import import_hkb_v2

    source = tmp_path / "snapshot"
    data = source / "artifacts/data"
    data.mkdir(parents=True)
    names = ("DOMAIN.jsonl", "SERIES.jsonl", "RECORDS.jsonl")
    for name in names:
        (data / name).write_text("{}\n", encoding="utf-8")
    manifest = {
        "schema_version": "2.0",
        "files": {name: {"sha256": "wrong", "bytes": 3} for name in names},
    }
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    destination = tmp_path / "data.sqlite"
    with pytest.raises(ValueError, match="checksum"):
        import_hkb_v2(source, destination)
    assert not destination.exists()


def test_scaffolder_preserves_existing_work(tmp_path):
    import json

    from faostat_qa.experiments import scaffold

    path = tmp_path / "experiment"
    scaffold(path)
    assert json.loads((path / "experiment.json").read_text())["request_cap"] == 2
    assert (path / "evidence").is_dir()
    with pytest.raises(FileExistsError):
        scaffold(path)


def test_structured_smoke_contract_rejects_invalid_output():
    from faostat_qa.experiments import StructuredQuery

    with pytest.raises(ValueError):
        StructuredQuery.model_validate(
            {"item": "Rice", "element": "CH4", "unit": "kt", "year": "2005"}
        )
    with pytest.raises(ValueError):
        StructuredQuery.model_validate(
            {
                "item": "Rice",
                "element": "CH4",
                "unit": "kt",
                "year": 2005,
                "invented": True,
            }
        )


def test_sqlite_vec_exact_and_filtered_search(tmp_path):
    from faostat_qa.vectors import SQLiteVecIndex

    index = SQLiteVecIndex(tmp_path / "vectors.sqlite", 2, "snapshot", "model-digest")
    index.add("rice-emissions", "GT", [1.0, 0.0])
    index.add("rice-index", "QI", [0.0, 1.0])
    assert index.search([1.0, 0.0], k=1)[0]["series_key"] == "rice-emissions"
    assert index.search([1.0, 0.0], contexts=("QI",))[0]["series_key"] == "rice-index"
    assert index.search([1.0, 0.0], allowed_keys=()) == []
    with pytest.raises(ValueError):
        index.search([1.0])
    with pytest.raises(ValueError):
        SQLiteVecIndex(tmp_path / "vectors.sqlite", 2, "other-snapshot", "model-digest")


def test_adapter_transport_cap_counts_actual_attempts(tmp_path, monkeypatch):
    import httpx

    from faostat_qa.adapter_experiment import metered_transport
    from faostat_qa.ollama import LANGUAGE_MODEL

    calls = []

    def transport(self, request):
        calls.append(request)
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", transport)
    (tmp_path / "evidence").mkdir()
    with metered_transport(tmp_path, cap=1), httpx.Client() as client:
        assert (
            client.post(
                "http://127.0.0.1:11434/v1/chat/completions",
                json={"model": LANGUAGE_MODEL},
            ).status_code
            == 200
        )
        with pytest.raises(RuntimeError, match="budget"):
            client.post(
                "http://127.0.0.1:11434/v1/chat/completions",
                json={"model": LANGUAGE_MODEL},
            )
    assert len(calls) == 1
    assert (tmp_path / "evidence/transport-1.request.json").exists()


def test_recorded_adapter_campaigns_keep_failure_and_success_distinct():
    import json
    from pathlib import Path

    from faostat_qa.experiments import StructuredQuery

    root = Path(__file__).resolve().parents[1] / "docs/evidence"
    previous = json.loads((root / "ollama-adapter-001/summary.json").read_text())
    corrected = json.loads((root / "ollama-adapter-002/summary.json").read_text())
    assert previous["required-tool"]["result_ok"] is False
    assert corrected["required-tool"]["result_ok"] is True
    assert corrected["transport_attempts"] == 3
    result = json.loads(
        (root / "ollama-adapter-002/evidence/required-tool.run.json").read_text()
    )
    events = []

    def visit(value):
        if isinstance(value, dict):
            events.extend(value.get("tool_events", []))
            for key, child in value.items():
                if key != "tool_events":
                    visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(result)
    expected = {
        "item": "Rice Cultivation",
        "element": "Emissions (CH4)",
        "unit": "kt",
        "year": 2005,
    }
    assert any(
        e["name"] == "record_query"
        and e["ok"]
        and e["input"] == expected
        and e["output"] == expected
        for e in events
    )
    structured = json.loads(
        (root / "ollama-adapter-002/evidence/structured.run.json").read_text()
    )
    assert StructuredQuery.model_validate(structured["data"]).model_dump() == expected


def test_frozen_golden_distinguishes_ambiguity_missing_and_incomplete():
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "benchmarks/rice-v1"
    gold = json.loads((root / "golden.json").read_text())
    cases = {case["case_id"]: case for case in gold["cases"]}
    assert len(cases) == 10
    assert cases["exact-methane"]["expected_rows"][0]["value"] == "5.459100"
    absent = cases["missing-year"]
    assert (
        absent["expected_series"]
        and absent["expected_contexts"] == ["GT"]
        and not absent["expected_rows"]
    )
    assert absent["verified_series_evidence"]
    ambiguous = cases["ambiguous-emissions"]
    assert len(ambiguous["candidate_series"]) == 3 and not ambiguous["expected_series"]
    assert ambiguous["reference_response"]["clarification"]
    partial = cases["unavailable-measure"]
    assert (
        partial["expected_action"] == "incomplete"
        and len(partial["expected_rows"]) == 1
    )
    assert partial["unresolved_measures"] == ["production_volume", "production_value"]
    assert not cases["unavailable-unit"]["expected_series"]
    assert json.loads((root / "verification.json").read_text())["passed"]


def test_generated_sql_is_read_only_and_schema_scoped(tmp_path):
    import sqlite3

    from faostat_qa.golden_campaign import SQLDraft, execute_model_sql

    path = tmp_path / "source.sqlite"
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE observations(row_id TEXT,series_id TEXT,year INTEGER,value TEXT)"
        )
        db.execute("INSERT INTO observations VALUES ('r1','s1',2020,'5.459100')")
    assert execute_model_sql(
        path,
        SQLDraft(
            action="query",
            sql="SELECT row_id FROM observations WHERE series_id=? AND year=?",
            parameters=["s1", 2020],
        ),
    ) == ["r1"]
    with pytest.raises(sqlite3.DatabaseError):
        execute_model_sql(
            path,
            SQLDraft(action="query", sql="DELETE FROM observations", parameters=[]),
        )
    with pytest.raises(sqlite3.DatabaseError):
        execute_model_sql(
            path,
            SQLDraft(
                action="query", sql="SELECT value FROM observations", parameters=[]
            ),
        )


def test_catalog_projection_uses_question_not_reference():
    from faostat_qa.golden_campaign import project_catalog

    catalog = {
        "areas": [
            {"area": "Mexico", "area_code": "138"},
            {"area": "India", "area_code": "100"},
        ],
        "measures": [{"element": "CH4"}],
    }
    assert project_catalog("Rice emissions in Mexico", catalog)["areas"] == [
        catalog["areas"][0]
    ]
    assert project_catalog("India and Mexico in 2020", catalog) == catalog
    assert project_catalog("Unknown location", catalog)["areas"] == []


def test_context_only_cli_preserves_campaign_budget_scope(monkeypatch, capsys):
    import sys

    import faostat_qa.golden_campaign
    from faostat_qa.cli import main

    captured = {}

    def campaign(reference, database, destination, **options):
        captured.update(options)
        return {"transport_cap": 10}

    monkeypatch.setattr(faostat_qa.golden_campaign, "run_golden_campaign", campaign)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "faostat-qa",
            "golden-campaign",
            "ref.json",
            "source.sqlite",
            "new-dir",
            "--composition",
            "legacy",
            "--context-only",
            "--project-entities",
        ],
    )
    main()
    assert captured == {"context_only": True, "project_entities": True}
    assert "10" in capsys.readouterr().out
