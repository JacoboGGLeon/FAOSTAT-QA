"""Freeze a new rice evaluation from source rows before executing either method."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from faostat_qa.recovered_sql_campaign import filehash

ROOT = Path(__file__).resolve().parent
SOURCE = Path("runs/ground-truth-004/source.sqlite")
PARENT = Path("benchmarks/rice-v1/golden.json")

# Each selector is (table, element, exact source, unit).
CH4 = ("GT", "7225", "FAO TIER 1", "kt")
GROSS = ("QI", "432", "", "")
PER_CAPITA = ("QI", "434", "", "")
CO2 = ("GT", "723113", "FAO TIER 1", "kt")
CO2_FROM_CH4 = ("GT", "724413", "FAO TIER 1", "kt")
SPECS = (
    (
        "viet-nam-cross-table",
        "For 2021, show Viet Nam's rice methane in kt using FAO TIER 1 alongside its gross production index.",
        "Viet Nam",
        [2021],
        [CH4, GROSS],
        "answer",
        [],
    ),
    (
        "bangladesh-two-years",
        "For 2017 and 2021, list the Bangladesh rice methane in kt reported by FAO TIER 1.",
        "Bangladesh",
        [2017, 2021],
        [CH4],
        "answer",
        [],
    ),
    (
        "philippines-index",
        "What was the Philippines rice per capita production index in 2018?",
        "Philippines",
        [2018],
        [PER_CAPITA],
        "answer",
        [],
    ),
    (
        "australia-source",
        "For 2017, give Australia's rice methane in kt using UNFCCC.",
        "Australia",
        [2017],
        [("GT", "7225", "UNFCCC", "kt")],
        "answer",
        [],
    ),
    (
        "pakistan-unspecified-emissions",
        "What were Pakistan's rice emissions in kt in 2022 using FAO TIER 1?",
        "Pakistan",
        [2022],
        [CH4, CO2, CO2_FROM_CH4],
        "clarify",
        [],
    ),
    (
        "korea-unspecified-index",
        "For 2022, what was the Republic of Korea rice production index?",
        "Republic of Korea",
        [2022],
        [GROSS, PER_CAPITA],
        "clarify",
        [],
    ),
    (
        "cambodia-co2eq-variants",
        "For 2016, report Cambodia's rice CO2eq emissions in kt under AR5 using FAO TIER 1.",
        "Cambodia",
        [2016],
        [CO2, CO2_FROM_CH4],
        "clarify",
        [],
    ),
    (
        "myanmar-unsupported-unit",
        "For 2021, show Myanmar's rice CH4 emissions in kg using FAO TIER 1.",
        "Myanmar",
        [2021],
        [("GT", "7225", "FAO TIER 1", "kg")],
        "unresolved_series",
        [],
    ),
    (
        "nepal-partial",
        "For 2015, give Nepal's rice production volume and its CH4 emissions in kt using FAO TIER 1.",
        "Nepal",
        [2015],
        [CH4],
        "incomplete",
        ["production_volume"],
    ),
    (
        "egypt-missing-year",
        "What was Egypt's rice gross production index in 1801?",
        "Egypt",
        [1801],
        [GROSS],
        "missing_observation",
        [],
    ),
)


def build():
    source_hash = filehash(SOURCE)
    if (
        source_hash
        != json.loads((SOURCE.parent / "checksums.json").read_text())[SOURCE.name]
    ):
        raise ValueError("Source hash mismatch")
    cases = []
    with closing(
        sqlite3.connect(SOURCE.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        for index, spec in enumerate(SPECS):
            case_id, question, area, years, selectors, action, unsupported = spec
            series = set()
            rows = []
            predicates = []
            for selector in selectors:
                params = [area, *selector]
                where = (
                    "area=? AND table_code=? AND element_code=? AND source=? AND unit=?"
                )
                predicates.append(dict(where=where, parameters=params))
                series.update(
                    r[0]
                    for r in db.execute(
                        f"SELECT DISTINCT series_id FROM observations WHERE {where}",
                        params,
                    )
                )
                if action != "clarify":
                    for year in years:
                        rows.extend(
                            dict(r)
                            for r in db.execute(
                                f"SELECT row_id,series_id,year,value FROM observations WHERE {where} AND year=?",
                                [*params, year],
                            )
                        )
            if action == "incomplete":
                volume = db.execute(
                    "SELECT count(*) FROM observations WHERE area=? AND item='Rice' AND element IN ('Production','Production quantity') AND lower(unit)='t'",
                    (area,),
                ).fetchone()[0]
                if volume:
                    raise ValueError("Volume is available in this snapshot")
            if len(series) != (0 if action == "unresolved_series" else len(selectors)):
                raise ValueError(f"Unexpected series cardinality for {case_id}")
            count = (
                len(series) * len(years) if action in {"answer", "incomplete"} else 0
            )
            if len(rows) != count:
                raise ValueError(f"Unexpected row cardinality for {case_id}")
            order = ["flat", "hkb"] if index % 2 == 0 else ["hkb", "flat"]
            cases.append(
                dict(
                    case_id=case_id,
                    question=question,
                    expected_action=action,
                    expected_series=[] if action == "clarify" else sorted(series),
                    candidate_series=sorted(series),
                    expected_rows=sorted(rows, key=lambda r: r["row_id"]),
                    unresolved_measures=unsupported,
                    reference_years=years,
                    source_predicates=predicates,
                    context_order=order,
                    sql_order=order[::-1],
                )
            )
    return dict(
        version="rice-heldout-v1",
        source_snapshot_id=json.loads(PARENT.read_text())["source_snapshot_id"],
        source_sha256=source_hash,
        cases=cases,
    )


if __name__ == "__main__":
    with (ROOT / "golden.json").open("x", encoding="utf-8") as out:
        out.write(json.dumps(build(), indent=2) + "\n")
