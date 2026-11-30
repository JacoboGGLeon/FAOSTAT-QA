"""Frozen ten-case campaign: shared NL interpretation, two retrievers, isolated NL2SQL."""

import hashlib
import json
import re
import sqlite3
import time
from collections import Counter
from contextlib import closing
from pathlib import Path
from typing import Literal
from urllib.request import urlopen

import agentic_systems as toolkit
from pydantic import BaseModel, ConfigDict

from .adapter_experiment import metered_transport
from .contracts import Measure, QuerySpec, SeriesCard
from .ollama import LANGUAGE_MODEL
from .retrieval import FlatRetriever, HKBRetriever


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    table: str
    element_code: str
    unit: str
    source_code: str


class Interpretation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    areas: list[str]
    years: list[int]
    measures: list[Choice]
    clarify: bool
    unsupported: list[str]


class SQLDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["query", "clarify", "unresolved", "incomplete"]
    sql: str
    parameters: list[str | int]


PARSE_INSTRUCTIONS = """Interpret the question using only the supplied rice catalog. Return JSON only, in American English. Preserve country codes, years, requested units and sources. Do not replace requested units with available units. GT is rice cultivation emissions; QI contains indices, not volume or value. CH4, CO2eq AR5 and CO2eq from CH4 AR5 are distinct elements. Gross and gross per capita indices are distinct. If an element is unspecified and ambiguous, set clarify=true and element_code="" (do not guess); still supply its table/unit/source. Empty QI units and absent QI source codes are "". Use source_code="3050" for FAO TIER 1. Report unavailable requested measures in unsupported, using production_volume and production_value for these concepts. Do not mark an unsupported unit as an unsupported measure: preserve the unit in measures. Do not infer whether observations exist. No observations or expected answers are provided."""
SQL_INSTRUCTIONS = """Generate SQLite selection SQL from the question and supplied series cards. Return JSON only. The sole authorized table is observations(row_id TEXT,series_id TEXT,table_code TEXT,area_code TEXT,item_code TEXT,element_code TEXT,unit TEXT,source_code TEXT,year INTEGER). Select only row_id, one column; bind filters with ? and parameters. Use the supplied series_id values and the requested years, not any other series. If the requested element is ambiguous among cards, action=clarify and sql="" with parameters=[]. If no series supports the requested unit, action=unresolved and no SQL. If volume/value are unavailable but emissions cards exist, action=incomplete and query the available emissions only. Otherwise action=query. QI indices cannot stand in for volume/value. An absent year must still be queried for an identified series. Do not invent row IDs or use expected answers. These cards are verified context supplied only to isolate SQL generation."""


def source_cards(db):
    rows = db.execute(
        "SELECT DISTINCT series_id,table_code,area_code,area,item_code,item,element_code,element,unit,source_code,source FROM observations ORDER BY series_id"
    ).fetchall()
    return tuple(
        SeriesCard(
            series_key=r["series_id"],
            context=r["table_code"],
            area_code=r["area_code"],
            item=r["item"],
            element=r["element"],
            unit=r["unit"],
            source_code=r["source_code"] or None,
            metadata={k: r[k] for k in r.keys()},
        )
        for r in rows
    )


def retrieve_interpretation(parsed, cards, kind, db):
    expanded = []
    for index, choice in enumerate(parsed.measures):
        matches = {
            (c.context, c.item, c.element)
            for c in cards
            if c.context == choice.table
            and (
                not choice.element_code
                or c.metadata["element_code"] == choice.element_code
            )
        }
        if not matches:
            matches = {
                (
                    choice.table,
                    "Rice Cultivation" if choice.table == "GT" else "Rice",
                    choice.element_code,
                )
            }
        for number, (context, item, element) in enumerate(sorted(matches)):
            expanded.append(
                Measure(
                    name=f"m{index}-{number}",
                    item=item,
                    element=element,
                    unit=choice.unit,
                    contexts=(context,),
                    source_code=choice.source_code or None,
                )
            )
    if not expanded or not parsed.areas or not parsed.years:
        return {
            "action": "clarify" if parsed.clarify else "unresolved_series",
            "series": [],
            "contexts": [],
            "rows": [],
            "candidates": [],
            "candidates_examined": 0,
        }
    query = QuerySpec(
        measures=tuple(expanded),
        entities=tuple(parsed.areas),
        years=tuple(parsed.years),
    )
    start = time.perf_counter()
    retrieval = kind(cards).retrieve(query)
    seconds = time.perf_counter() - start
    candidates = sorted(
        {c.series_key for s in retrieval.selections for c in s.candidates}
    )
    keys = sorted(
        {
            s.candidates[0].series_key
            for s in retrieval.selections
            if s.status == "resolved"
        }
    )
    unresolved = any(s.status != "resolved" for s in retrieval.selections)
    rows = []
    missing = []
    for key in keys:
        for year in parsed.years:
            records = db.execute(
                "SELECT row_id FROM observations WHERE series_id=? AND year=? ORDER BY row_id",
                (key, year),
            ).fetchall()
            rows.extend(r[0] for r in records)
            if not records:
                missing.append([key, year])
    action = (
        "clarify"
        if parsed.clarify
        else "unresolved_series"
        if unresolved
        else "incomplete"
        if parsed.unsupported
        else "missing_observation"
        if missing
        else "answer"
    )
    if action == "clarify":
        keys = []
        rows = []
    return {
        "action": action,
        "series": keys,
        "contexts": list(retrieval.contexts_selected),
        "rows": rows,
        "candidates": candidates,
        "candidates_examined": retrieval.candidates_examined,
        "retrieval_seconds": seconds,
        "missing_observations": missing,
        "trace": retrieval.model_dump(),
    }


def execute_model_sql(path, draft):
    if not draft.sql.strip():
        return []
    allowed = {
        "row_id",
        "series_id",
        "table_code",
        "area_code",
        "item_code",
        "element_code",
        "unit",
        "source_code",
        "year",
    }

    def authorize(action, table, column, database, trigger):
        if action == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if (
            action == sqlite3.SQLITE_READ
            and table == "observations"
            and column in allowed
        ):
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    with closing(
        sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.execute("PRAGMA query_only=ON")
        db.set_authorizer(authorize)
        # Bound VM work; a malformed model query cannot run indefinitely.
        remaining = [1000]

        def progress():
            remaining[0] -= 1
            return remaining[0] <= 0

        db.set_progress_handler(progress, 1000)
        cursor = db.execute(draft.sql, draft.parameters)
        if [c[0] for c in cursor.description] != ["row_id"]:
            raise ValueError("SQL must return only row_id")
        return [r[0] for r in cursor.fetchmany(50001)]


def project_catalog(question, catalog):
    """Project entities by exact names in the question, never by golden identities."""
    areas = [
        row
        for row in catalog["areas"]
        if re.search(r"\b" + re.escape(row["area"]) + r"\b", question, re.IGNORECASE)
    ]
    return {"areas": areas, "measures": catalog["measures"]}


def run_golden_campaign(
    reference, database, destination, project_entities=False, context_only=False
):
    if toolkit.__version__ != "2.1.9":
        raise ValueError("SDK mismatch")
    reference = Path(reference)
    database = Path(database)
    root = Path(destination)
    root.mkdir(parents=True, exist_ok=False)
    (root / "evidence").mkdir()
    golden = json.loads(reference.read_text())
    profile = json.loads(Path("configs/ollama.adapter.verified.json").read_text())
    with urlopen("http://127.0.0.1:11434/api/tags", timeout=10) as response:
        inventory = json.load(response)
    digest = next(
        m["digest"] for m in inventory["models"] if m["name"] == LANGUAGE_MODEL
    )
    if digest != profile["digest"]:
        raise ValueError("Verified model digest changed")

    def filehash(path):
        h = hashlib.sha256()
        with Path(path).open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                h.update(block)
        return h.hexdigest()

    checks = json.loads((database.parent / "checksums.json").read_text())
    if filehash(database) != checks[database.name]:
        raise ValueError("Source database changed")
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
    interpreter = toolkit.Agent(
        "NL2Context_interpretation",
        runtime=runtime,
        framework=toolkit.framework("native"),
        instructions=PARSE_INSTRUCTIONS,
        contract={"output_schema": Interpretation.model_json_schema()},
    )
    generator = toolkit.Agent(
        "NL2SQL_controlled_context",
        runtime=runtime,
        framework=toolkit.framework("native"),
        instructions=SQL_INSTRUCTIONS,
        contract={"output_schema": SQLDraft.model_json_schema()},
    )
    frozen = {
        "sdk": toolkit.__version__,
        "model": LANGUAGE_MODEL,
        "digest": digest,
        "request_cap": 10 if context_only else 20,
        "project_entities": project_entities,
        "context_only": context_only,
        "reference_sha256": filehash(reference),
        "database_sha256": filehash(database),
        "source_snapshot_id": golden["source_snapshot_id"],
        "profile": runtime.model_dump(),
        "prompts": {"interpretation": PARSE_INSTRUCTIONS, "sql": SQL_INSTRUCTIONS},
        "schemas": {
            "interpretation": Interpretation.model_json_schema(),
            "sql": SQLDraft.model_json_schema(),
        },
        "design": (
            "10 shared interpretation calls followed by flat/HKB retrieval; SQL not run. No embedding calls."
            if context_only
            else "10 shared interpretation calls, flat/HKB retrieval over identical cards; 10 isolated SQL calls with reference-selected metadata only. Not full end-to-end generated SQL for each retriever. No embedding calls: metadata-matching profile."
        ),
    }
    (root / "frozen.json").write_text(json.dumps(frozen, indent=2), encoding="utf-8")
    results = []
    with (
        closing(
            sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db,
        metered_transport(root, cap=10 if context_only else 20),
    ):
        db.row_factory = sqlite3.Row
        cards = source_cards(db)
        catalog = {
            "areas": [
                dict(r)
                for r in db.execute(
                    "SELECT DISTINCT area_code,area FROM observations ORDER BY area_code"
                )
            ],
            "measures": [
                dict(r)
                for r in db.execute(
                    "SELECT DISTINCT table_code,item,element_code,element,unit,source_code,source FROM observations ORDER BY table_code,element_code,source_code"
                )
            ],
        }
        (root / "catalog.json").write_text(
            json.dumps(catalog, indent=2), encoding="utf-8"
        )
        for case in golden["cases"]:
            item = {
                "case_id": case["case_id"],
                "question": case["question"],
                "nl2context": {},
                "nl2sql": {},
            }
            start = time.perf_counter()
            result = interpreter.run(
                {
                    "question": case["question"],
                    "catalog": project_catalog(case["question"], catalog)
                    if project_entities
                    else catalog,
                },
                timeout_s=150,
            )
            (root / "evidence" / f"{case['case_id']}.context.run.json").write_text(
                json.dumps(result.evidence(), indent=2), encoding="utf-8"
            )
            context_seconds = time.perf_counter() - start
            try:
                if not result.ok:
                    raise ValueError("Interpretation actor failed")
                parsed = Interpretation.model_validate(result.data)
                for name, kind in [("flat", FlatRetriever), ("hkb", HKBRetriever)]:
                    observed = retrieve_interpretation(parsed, cards, kind, db)
                    expected_ids = [r["row_id"] for r in case["expected_rows"]]
                    metrics = {
                        "action_exact": observed["action"] == case["expected_action"],
                        "series_exact": set(observed["series"])
                        == set(case["expected_series"]),
                        "contexts_exact": set(observed["contexts"])
                        == set(case["expected_contexts"]),
                        "rows_exact": Counter(observed["rows"])
                        == Counter(expected_ids),
                    }
                    if case["expected_action"] == "clarify":
                        metrics["candidates_exact"] = set(
                            observed["candidates"]
                        ) == set(case["candidate_series"])
                    item["nl2context"][name] = {
                        "passed": all(metrics.values()),
                        "metrics": metrics,
                        "observed": observed,
                        "interpretation_seconds_shared": context_seconds,
                    }
            except Exception as exc:
                item["nl2context"] = {"error": str(exc), "passed": False}
            if not context_only:
                # Reference-selected cards contain metadata only: never values, row IDs, answers, actions, or reference SQL.
                selected = set(case["expected_series"]) | set(case["candidate_series"])
                oracle = [c.metadata for c in cards if c.series_key in selected]
                start = time.perf_counter()
                sql_result = generator.run(
                    {
                        "question": case["question"],
                        "series_cards": oracle,
                        "available_measures": catalog["measures"],
                    },
                    timeout_s=150,
                )
                (root / "evidence" / f"{case['case_id']}.sql.run.json").write_text(
                    json.dumps(sql_result.evidence(), indent=2), encoding="utf-8"
                )
                try:
                    if not sql_result.ok:
                        raise ValueError("SQL actor failed")
                    draft = SQLDraft.model_validate(sql_result.data)
                    observed_rows = execute_model_sql(database, draft)
                    expected_action = {
                        "answer": "query",
                        "missing_observation": "query",
                        "unresolved_series": "unresolved",
                        "clarify": "clarify",
                        "incomplete": "incomplete",
                    }[case["expected_action"]]
                    rows_exact = Counter(observed_rows) == Counter(
                        r["row_id"] for r in case["expected_rows"]
                    )
                    must_abstain = case["expected_action"] in (
                        "clarify",
                        "unresolved_series",
                    )
                    abstention_exact = (
                        not draft.sql.strip()
                        if must_abstain
                        else bool(draft.sql.strip())
                    )
                    item["nl2sql"] = {
                        "passed": draft.action == expected_action
                        and rows_exact
                        and abstention_exact,
                        "action_exact": draft.action == expected_action,
                        "rows_exact": rows_exact,
                        "abstention_exact": abstention_exact,
                        "draft": draft.model_dump(),
                        "observed_row_ids": observed_rows,
                        "seconds": time.perf_counter() - start,
                    }
                except Exception as exc:
                    item["nl2sql"] = {
                        "passed": False,
                        "error": str(exc),
                        "seconds": time.perf_counter() - start,
                    }
            else:
                item["nl2sql"] = {"status": "not_run", "passed": None}
            results.append(item)
            (root / "results.json").write_text(
                json.dumps(results, indent=2), encoding="utf-8"
            )
            print(
                json.dumps(
                    {
                        "case": case["case_id"],
                        "context": {
                            k: v.get("passed") if isinstance(v, dict) else v
                            for k, v in item["nl2context"].items()
                            if k in ("flat", "hkb", "passed")
                        },
                        "sql": item["nl2sql"]["passed"],
                    }
                ),
                flush=True,
            )
    with closing(sqlite3.connect(root / "budget.sqlite")) as db:
        attempts = db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
    summary = {
        "cases": len(results),
        "flat_passed": sum(
            r["nl2context"].get("flat", {}).get("passed", False) for r in results
        ),
        "hkb_passed": sum(
            r["nl2context"].get("hkb", {}).get("passed", False) for r in results
        ),
        "sql_passed": None
        if context_only
        else sum(bool(r["nl2sql"]["passed"]) for r in results),
        "sql_cases": 0 if context_only else len(results),
        "transport_attempts": attempts,
        "scope": frozen["design"],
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
