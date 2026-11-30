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
    assert message_size(payload) <= 3300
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


def test_recovered_sql_cli_forwards_without_inference(monkeypatch, capsys):
    import sys

    import faostat_qa.recovered_sql_campaign as campaign
    from faostat_qa.cli import main

    calls = []
    monkeypatch.setattr(
        campaign,
        "run_recovered_sql_campaign",
        lambda *args: calls.append(args) or {"attempts": 20},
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
        ],
    )
    main()
    assert calls == [(Path("gold"), Path("source"), Path("contexts"), Path("new-dir"))]
    assert "20" in capsys.readouterr().out
