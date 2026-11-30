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
    limited = Catalog(catalog.path, max_candidates=1).search("Mexico rice emissions")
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
        {"question": "Mexico rice methane in 2020"}, timeout_s=20
    )
    assert not result.ok or not result.data.get("model_ok")


@pytest.mark.parametrize("compliant", [True, False])
def test_actual_sdk_wire_contains_only_bounded_payload(catalog, monkeypatch, compliant):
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
        assert (
            "response_format" not in payload
        )  # SDK 2.1.9: prompt + post-validation only.
        assert '"minItems": 1' in payload["messages"][0]["content"]
        assert '"enum": ["c0"]' in payload["messages"][0]["content"]
        content = {
            "action": "select",
            "selected_ids": ["c0"],
            "ambiguity_ids": [],
            "unsupported": [],
        }
        if not compliant:
            content = dict(
                action="unresolved", selected_ids=[], ambiguity_ids=[], unsupported=[]
            )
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
    assert result.ok is compliant and len(requests) == 1
    assert result.data.get("model_ok", False) is compliant
    if not compliant:
        assert "unresolved" in json.dumps(result.evidence())
        assert "output_schema_mismatch" in json.dumps(result.evidence())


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
            selected_ids=[g["options"][0] for g in payload["candidates"]["coverage"]],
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


@pytest.mark.parametrize("method", ["flat", "hkb"])
@pytest.mark.parametrize(
    "question,selection",
    [
        (
            "India and Mexico CH4 in 2020",
            dict(
                action="select", selected_ids=["c0"], ambiguity_ids=[], unsupported=[]
            ),
        ),
        (
            "Mexico emissions in 2020",
            dict(
                action="select", selected_ids=["c0"], ambiguity_ids=[], unsupported=[]
            ),
        ),
        (
            "Mexico CH4 and gross index in 2020",
            dict(
                action="select", selected_ids=["c0"], ambiguity_ids=[], unsupported=[]
            ),
        ),
        (
            "Mexico production volume and CH4 in 2020",
            dict(
                action="incomplete",
                selected_ids=["c0"],
                ambiguity_ids=[],
                unsupported=["c1"],
            ),
        ),
    ],
)
def test_coverage_rejects_omission_guess_and_invalid_missing_labels(
    catalog, method, question, selection
):
    result = build_nl2context(method, catalog, lambda p: selection).run(
        {"question": question}, timeout_s=20
    )
    assert result.ok and not result.data["model_ok"]
    assert result.data["actor_decision"] == selection
    assert result.data["validation_errors"]


@pytest.mark.parametrize("method", ["flat", "hkb"])
def test_partial_evidence_preserves_available_and_names_missing(catalog, method):
    result = build_nl2context(
        method,
        catalog,
        lambda p: dict(
            action="incomplete",
            selected_ids=["c0"],
            ambiguity_ids=[],
            unsupported=["production_volume", "production_value"],
        ),
    ).run(
        {"question": "Mexico production volume, production value, and CH4 in 2020"},
        timeout_s=20,
    )
    assert result.ok and result.data["model_ok"]
    assert result.data["selected_series"] == ["native-methane"]


@pytest.mark.parametrize("method", ["flat", "hkb"])
def test_all_alternatives_required_for_clarification(catalog, method):
    result = build_nl2context(
        method,
        catalog,
        lambda p: dict(
            action="clarify",
            selected_ids=[],
            ambiguity_ids=["c0", "c1"],
            unsupported=[],
        ),
    ).run({"question": "Mexico emissions in 2020"}, timeout_s=20)
    assert result.ok and result.data["model_ok"]
    assert set(result.data["packet"]["mapping"].values()) == {
        "native-methane",
        "native-co2",
    }


def test_unseen_co2_unit_source_and_scope_limits(catalog):
    found = catalog.search("Mexico CO2eq AR5 emissions in kt 2020")
    assert [r["series_id"] for r in found["candidates"]] == ["native-co2"]
    assert not catalog.search("Mexico CH4 emissions in kg 2020")["candidates"]
    assert not catalog.search("Mexico CH4 using FAO TIER 9 in 2020")["candidates"]
    assert not catalog.search("Mexico CH4 using FAO TIER 10 in 2020")["candidates"]
    found = Catalog(catalog.path, max_candidates=1).search("Mexico emissions in 2020")
    assert found["truncated"]
    with pytest.raises(ValueError, match="Incomplete retrieval"):
        pack_candidates("Mexico emissions in 2020", found)


def test_source_alternatives_and_alias_order_are_not_arbitrary():
    from faostat_qa.catalog_context import SelectionDecision
    from faostat_qa.coverage import coverage_groups, validate_coverage

    rows = [
        dict(
            series_id="b",
            area_code="42",
            area="Canada",
            element="Emissions (CH4)",
            unit="kt",
            source="Source B",
        ),
        dict(
            series_id="a",
            area_code="42",
            area="Canada",
            element="Emissions (CH4)",
            unit="kt",
            source="Source A",
        ),
    ]
    groups = coverage_groups(
        "Canada CH4 in 2021",
        dict(
            candidates=rows,
            entities=[dict(area="Canada", area_code="42")],
            truncated=False,
        ),
        {"x": "a", "z": "b"},
    )
    assert set(groups[0]["options"]) == {"x", "z"}
    validate_coverage(
        SelectionDecision(
            action="clarify", selected_ids=[], ambiguity_ids=["z", "x"], unsupported=[]
        ),
        groups,
    )
    with pytest.raises(ValueError):
        validate_coverage(
            SelectionDecision(
                action="select", selected_ids=["x"], ambiguity_ids=[], unsupported=[]
            ),
            groups,
        )


def test_gross_index_does_not_silently_include_per_capita_variant():
    from faostat_qa.coverage import matches, measure_specs

    gross = dict(element="Gross Production Index Number (2014-2016 = 100)", unit="")
    capita = dict(
        element="Gross per capita Production Index Number (2014-2016 = 100)", unit=""
    )
    assert matches(gross, "index_gross", "gross index")
    assert not matches(capita, "index_gross", "gross index")
    assert matches(capita, "index_capita", "per-capita index")
    assert measure_specs("CH4 and CO2eq emissions, gross and per-capita indices") == [
        "ch4",
        "co2eq",
        "index_gross",
        "index_capita",
    ]


@pytest.mark.parametrize(
    "groups,expected",
    [
        (
            [dict(options=["b", "a"], measure="emissions")],
            dict(
                action="clarify",
                selected_ids=[],
                ambiguity_ids=["a", "b"],
                unsupported=[],
            ),
        ),
        (
            [
                dict(options=["x"], measure="ch4"),
                dict(options=[], measure="production_volume"),
            ],
            dict(
                action="incomplete",
                selected_ids=["x"],
                ambiguity_ids=[],
                unsupported=["production_volume"],
            ),
        ),
        (
            [dict(options=[], measure="ch4")],
            dict(
                action="unresolved",
                selected_ids=[],
                ambiguity_ids=[],
                unsupported=["ch4"],
            ),
        ),
    ],
)
def test_per_query_contract_uses_metadata_only(groups, expected):
    from jsonschema import Draft202012Validator

    from faostat_qa.catalog_context import decision_schema

    schema = decision_schema(groups)
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    assert not list(validator.iter_errors(expected))
    reordered = {
        k: list(reversed(v)) if isinstance(v, list) else v for k, v in expected.items()
    }
    assert not list(validator.iter_errors(reordered))
    wrong = dict(expected, unsupported=["USD", "2020"])
    assert list(validator.iter_errors(wrong))


def test_mixed_ambiguous_and_missing_scope_stays_unsupported():
    from faostat_qa.catalog_context import decision_schema

    with pytest.raises(ValueError):
        decision_schema(
            [
                dict(options=["a", "b"], measure="emissions"),
                dict(options=[], measure="production_volume"),
            ]
        )


def test_l3_routes_methane_by_measure_compatibility_not_table_code(catalog):
    with sqlite3.connect(catalog.path) as db:
        db.execute("DROP TABLE context_signatures")
        db.execute(
            "UPDATE series SET table_code='EMISSION_SOURCE' WHERE table_code='GT'"
        )
        db.execute("UPDATE series SET table_code='INDEX_SOURCE' WHERE table_code='QI'")

    synonym = catalog.contexts("Mexico methane and gross production index for 2020?")
    explicit = catalog.contexts(
        "Mexico CH4 emissions and gross production index for 2020?"
    )
    assert synonym == explicit
    assert synonym["contexts"] == ["EMISSION_SOURCE", "INDEX_SOURCE"]
    assert catalog.contexts("Mexico gross production index for 2020?")["contexts"] == [
        "INDEX_SOURCE"
    ]
    assert catalog.contexts("Mexico methane in USD for 2020?")["contexts"] == []


def test_l3_keeps_all_three_compatible_tables(catalog):
    with sqlite3.connect(catalog.path) as db:
        db.execute("DROP TABLE context_signatures")
        db.execute(
            "UPDATE series SET table_code='THIRD_SOURCE' WHERE series_id='native-india'"
        )

    route = catalog.contexts("Mexico methane and gross production index for 2020?")
    assert set(route["contexts"]) == {"GT", "QI", "THIRD_SOURCE"}
    assert route["examined_contexts"] == 3
    assert not route["context_truncated"]


def test_l3_router_accepts_an_independent_domain_policy():
    from faostat_qa.catalog_context import route_contexts

    signatures = [
        {"table_code": "land", "kind": "temperature"},
        {"table_code": "ocean", "kind": "salinity"},
        {"table_code": "land", "kind": "temperature"},
        {"table_code": "weather", "kind": "precipitation"},
    ]
    route = route_contexts(
        signatures,
        ["salinity", "temperature"],
        lambda entry, requirement: entry["kind"] == requirement,
        limit=2,
    )
    assert route["contexts"] == ["land", "ocean"]
    assert route["scores"] == {"land": 1, "ocean": 1, "weather": 0}
    assert not route["context_truncated"]
