import json
import sqlite3

import pytest

from faostat_qa.catalog_context import (
    Catalog,
    build_catalog,
    build_nl2context,
    pack_candidates,
)


@pytest.fixture
def catalog(tmp_path):
    source = tmp_path / "source.sqlite"
    with sqlite3.connect(source) as db:
        db.execute(
            "CREATE TABLE observations(series_id TEXT,table_code TEXT,area_code TEXT,area TEXT,item TEXT,element_code TEXT,element TEXT,unit TEXT,source_code TEXT,source TEXT,value TEXT)"
        )
        db.executemany(
            "INSERT INTO observations VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [
                (
                    "native-methane",
                    "GT",
                    "138",
                    "Mexico",
                    "Rice Cultivation",
                    "7225",
                    "Emissions (CH4)",
                    "kt",
                    "3050",
                    "FAO TIER 1",
                    "SECRET_OBSERVATION",
                ),
                (
                    "native-co2",
                    "GT",
                    "138",
                    "Mexico",
                    "Rice Cultivation",
                    "723113",
                    "Emissions (CO2eq) (AR5)",
                    "kt",
                    "3050",
                    "FAO TIER 1",
                    "SECRET_OBSERVATION",
                ),
                (
                    "native-index",
                    "QI",
                    "138",
                    "Mexico",
                    "Rice",
                    "432",
                    "Gross Production Index Number (2014-2016 = 100)",
                    "",
                    "",
                    "",
                    "SECRET_OBSERVATION",
                ),
                (
                    "native-india",
                    "GT",
                    "100",
                    "India",
                    "Rice Cultivation",
                    "7225",
                    "Emissions (CH4)",
                    "kt",
                    "3050",
                    "FAO TIER 1",
                    "SECRET_OBSERVATION",
                ),
            ],
        )
    path = tmp_path / "catalog.sqlite"
    build_catalog(source, path)
    return Catalog(path)


@pytest.mark.parametrize("method", ["flat", "hkb"])
def test_tools_precede_bounded_model_projection(catalog, method):
    observed = []

    def decide(payload):
        observed.append(payload)
        assert set(payload) == {"question", "candidates"}
        assert "SECRET_OBSERVATION" not in json.dumps(payload)
        assert "native-methane" not in json.dumps(payload)
        assert len(payload["candidates"]["rows"]) <= 8
        return {
            "action": "select",
            "selected_ids": ["c0"],
            "ambiguity_ids": [],
            "unsupported": [],
        }

    result = build_nl2context(method, catalog, decide).run(
        {"question": "Mexico rice CH4 emissions, FAO TIER 1, 2020"}, timeout_s=20
    )
    assert result.ok and result.data["model_ok"] and len(observed) == 1
    assert result.data["packet"]["input_bytes_upper_bound"] <= 3300
    events = [e.name for run in result.walk() for e in run.tool_events]
    assert "compact_candidates" in events
    assert ("search_flat_catalog" in events) == (method == "flat")
    if method == "hkb":
        assert "select_l3_contexts" in events and "search_l2_series" in events
    assert all(run.check_invariants().ok for run in result.walk())


def test_limits_and_ambiguity_alternatives(catalog):
    retrieval = catalog.search("Mexico rice emissions FAO TIER 1")
    assert {"7225", "723113"} <= {r["element_code"] for r in retrieval["candidates"]}
    limited = Catalog(catalog.path, max_candidates=1).search("Mexico rice")
    assert len(limited["candidates"]) == 1 and limited["truncated"]
    with pytest.raises(ValueError):
        pack_candidates("x" * 5000, retrieval)
    with pytest.raises(FileExistsError):
        build_catalog(catalog.path, catalog.path)
    with catalog.connection() as db:
        with pytest.raises(sqlite3.OperationalError):
            db.execute("DELETE FROM series")
        with pytest.raises(sqlite3.OperationalError):
            db.execute("SELECT value FROM series")


def test_out_of_packet_selection_is_rejected(catalog):
    def decide(payload):
        return {
            "action": "select",
            "selected_ids": ["invented"],
            "ambiguity_ids": [],
            "unsupported": [],
        }

    result = build_nl2context("flat", catalog, decide).run(
        {"question": "Mexico rice methane"}, timeout_s=20
    )
    assert not result.ok or not result.data.get("model_ok")


def test_actual_sdk_wire_contains_only_bounded_payload(catalog, monkeypatch):
    pytest.importorskip("openai")
    import httpx

    requests = []

    def respond(transport, request):
        payload = json.loads(request.content)
        requests.append(payload)
        body = json.dumps(payload["messages"])
        assert len(body.encode()) <= 3300
        assert "SECRET_OBSERVATION" not in body and "native-methane" not in body
        assert "native-co2" not in body
        assert "columns" in body
        content = {
            "action": "select",
            "selected_ids": ["c0"],
            "ambiguity_ids": [],
            "unsupported": [],
        }
        return httpx.Response(
            200,
            json={
                "id": "offline",
                "object": "chat.completion",
                "created": 0,
                "model": payload["model"],
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(content),
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 1,
                    "completion_tokens": 1,
                    "total_tokens": 2,
                },
            },
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    result = build_nl2context("hkb", catalog).run(
        {"question": "Mexico rice CH4 emissions in 2020"}, timeout_s=20
    )
    assert result.ok and result.data["model_ok"] and len(requests) == 1, (
        result.errors,
        requests,
    )


def test_default_cli_uses_tool_first_and_freezes_limits(monkeypatch, capsys):
    import sys

    import faostat_qa.tool_context_campaign
    from faostat_qa.cli import main

    options = {}

    def run(reference, database, destination, **limits):
        options.update(limits)
        return {"composition": "tool-first"}

    monkeypatch.setattr(
        faostat_qa.tool_context_campaign, "run_tool_context_campaign", run
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "faostat-qa",
            "golden-campaign",
            "reference",
            "database",
            "new-run",
            "--max-candidates",
            "4",
            "--input-budget-bytes",
            "3000",
        ],
    )
    main()
    assert options == {"max_candidates": 4, "max_input_bytes": 3000}
    assert "tool-first" in capsys.readouterr().out


def test_transport_guard_rejects_oversized_messages_without_request(
    tmp_path, monkeypatch
):
    import httpx

    from faostat_qa.adapter_experiment import metered_transport
    from faostat_qa.ollama import LANGUAGE_MODEL

    def forbidden(*args, **kwargs):
        raise AssertionError("Transport must not be reached")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", forbidden)
    (tmp_path / "evidence").mkdir()
    with (
        metered_transport(tmp_path, cap=1, max_message_bytes=100),
        httpx.Client() as client,
    ):
        with pytest.raises(RuntimeError, match="bounded input"):
            client.post(
                "http://127.0.0.1:11434/v1/chat/completions",
                json={
                    "model": LANGUAGE_MODEL,
                    "messages": [{"role": "user", "content": "x" * 200}],
                },
            )
    assert not (tmp_path / "budget.sqlite").exists()


@pytest.mark.parametrize(
    "years,ambiguity,selected",
    [
        ([], [], ["c0"]),
        ([2014, 2016, 2020], [], ["c0"]),
        ([2020], ["c1"], ["c0"]),
        ([2020], [], []),
    ],
)
def test_semantic_validation_rejects_invalid_answers(years, ambiguity, selected):
    from faostat_qa.catalog_context import validate_decision

    with pytest.raises(ValueError):
        validate_decision(
            "Mexico index in 2020 (2014-2016 = 100)",
            dict(
                action="select",
                selected_ids=selected,
                ambiguity_ids=ambiguity,
                years=years,
                unsupported=[],
            ),
            {"c0": "s0", "c1": "s1"},
        )


def test_explicit_year_profile():
    from faostat_qa.catalog_context import requested_years

    assert requested_years("2019 and 2020 index (2014-2016 = 100)") == [2019, 2020]
    assert requested_years("emissions in 1800") == [1800]
    with pytest.raises(ValueError):
        requested_years("2019-2020")


@pytest.mark.parametrize("method", ["flat", "hkb"])
def test_packing_preserves_multicountry_candidates(catalog, method):
    def decide(payload):
        assert len(payload["candidates"]["rows"]) >= 2
        return dict(
            action="select",
            selected_ids=["c0"],
            ambiguity_ids=[],
            unsupported=[],
        )

    result = build_nl2context(method, catalog, decide).run(
        {"question": "India and Mexico CH4 in 2020"}, timeout_s=20
    )
    assert result.ok and result.data["model_ok"]
    found = {c["series_id"] for c in result.data["retrieval_evidence"]["candidates"]}
    assert found == set(result.data["packet"]["mapping"].values())


@pytest.mark.parametrize(
    "question",
    [
        "Mexico rice latest",
        "Mexico rice since 2020",
        "Mexico rice 2020 to 2021",
        "Mexico rice 2100",
        "Mexico rice 2020.5",
    ],
)
def test_unsupported_temporal_scope_rejected(question):
    from faostat_qa.catalog_context import requested_years

    with pytest.raises(ValueError):
        requested_years(question)


@pytest.mark.parametrize("method", ["flat", "hkb"])
def test_years_owned_by_tool_not_actor(catalog, method):
    from faostat_qa.catalog_context import decision_schema

    assert "years" not in decision_schema()["properties"]
    result = build_nl2context(
        method,
        catalog,
        lambda p: dict(
            action="select", selected_ids=["c0"], ambiguity_ids=[], unsupported=[]
        ),
    ).run({"question": "Mexico CH4 in 2019 and 2020"}, timeout_s=20)
    assert result.ok and result.data["model_ok"]
    assert result.data["decision"]["years"] == [2019, 2020]
    assert "years" not in result.data["actor_decision"]
    assert result.data["temporal_scope"]["source"] == "question"


def test_actor_cannot_override_tool_years(catalog):
    result = build_nl2context(
        "flat",
        catalog,
        lambda p: dict(
            action="select",
            selected_ids=["c0"],
            ambiguity_ids=[],
            unsupported=[],
            years=[1999],
        ),
    ).run({"question": "Mexico CH4 in 2020"}, timeout_s=20)
    assert not result.ok
