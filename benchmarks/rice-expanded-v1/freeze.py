"""Freeze reference series, rows, and pair order before running retrieval."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from faostat_qa.recovered_sql_campaign import filehash

CH4 = ("GT", "7225", "FAO TIER 1", "kt")
GROSS = ("QI", "432", "", "")
CAPITA = ("QI", "434", "", "")
PADDY = ("QCL", "5510", "", "t")
CASES = (
    (
        "brazil-three-tables",
        "For 2020, show Brazil's rice production volume, methane in kt using FAO TIER 1, and gross production index.",
        "Brazil",
        [2020],
        (CH4, GROSS, PADDY),
        "answer",
    ),
    (
        "thailand-production",
        "What was Thailand's rice production volume in 2020?",
        "Thailand",
        [2020],
        (PADDY,),
        "answer",
    ),
    (
        "viet-nam-three-tables",
        "For 2021, give Viet Nam's rice production volume, CH4 emissions in kt using FAO TIER 1, and per capita production index.",
        "Viet Nam",
        [2021],
        (CH4, CAPITA, PADDY),
        "answer",
    ),
    (
        "japan-methane-source",
        "For 2020, give Japan's rice methane in kt as reported by UNFCCC.",
        "Japan",
        [2020],
        (("GT", "7225", "UNFCCC", "kt"),),
        "answer",
    ),
    (
        "india-three-tables-two-years",
        "For 2019 and 2020, give India's rice production volume, methane in kt using FAO TIER 1, and gross production index.",
        "India",
        [2019, 2020],
        (CH4, GROSS, PADDY),
        "answer",
    ),
    (
        "bangladesh-production-and-index",
        "For 2021, show Bangladesh rice production volume and its gross production index.",
        "Bangladesh",
        [2021],
        (PADDY, GROSS),
        "answer",
    ),
    (
        "indonesia-methane-and-index",
        "For 2019, show Indonesia's rice methane in kt using FAO TIER 1 and its gross production index.",
        "Indonesia",
        [2019],
        (CH4, GROSS),
        "answer",
    ),
    (
        "nepal-index-ambiguity",
        "For 2020, show Nepal's rice production index.",
        "Nepal",
        [2020],
        (GROSS, CAPITA),
        "clarify",
    ),
    (
        "egypt-absent-year",
        "What was the Egypt rice production volume in 1800?",
        "Egypt",
        [1800],
        (PADDY,),
        "missing_observation",
    ),
    (
        "australia-incompatible-unit",
        "For 2020, show Australia's rice methane in kg using UNFCCC.",
        "Australia",
        [2020],
        (("GT", "7225", "UNFCCC", "kg"),),
        "unresolved_series",
    ),
)


def build(database):
    meta = json.loads((database.parent / "manifest.json").read_text())
    source_hash = filehash(database)
    if source_hash != meta["source_sha256"]:
        raise ValueError("Expanded source differs from its snapshot manifest")
    cases = []
    with closing(
        sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        where = "area=? AND table_code=? AND element_code=? AND source=? AND unit=?"
        for index, (name, prompt, area, years, selectors, action) in enumerate(CASES):
            ids = set()
            rows = []
            predicates = []
            for selector in selectors:
                args = (area, *selector)
                predicates.append(dict(where=where, parameters=args))
                ids.update(
                    r[0]
                    for r in db.execute(
                        f"SELECT DISTINCT series_id FROM observations WHERE {where}",
                        args,
                    )
                )
                if action != "clarify":
                    for year in years:
                        rows.extend(
                            dict(r)
                            for r in db.execute(
                                f"SELECT row_id,series_id,year,value FROM observations WHERE {where} AND year=?",
                                (*args, year),
                            )
                        )
            expected_ids = 0 if action == "unresolved_series" else len(selectors)
            expected_rows = expected_ids * len(years) if action == "answer" else 0
            if len(ids) != expected_ids or len(rows) != expected_rows:
                raise ValueError(f"Unexpected source cardinality in {name}")
            order = ["flat", "hkb"] if index % 2 == 0 else ["hkb", "flat"]
            cases.append(
                dict(
                    case_id=name,
                    question=prompt,
                    expected_action=action,
                    expected_series=sorted(ids) if action != "clarify" else [],
                    candidate_series=sorted(ids),
                    expected_rows=sorted(rows, key=lambda r: r["row_id"]),
                    unresolved_measures=[],
                    reference_years=years,
                    source_predicates=predicates,
                    context_order=order,
                    sql_order=order[::-1],
                )
            )
    return dict(
        version="rice-expanded-v1",
        source_snapshot_id=meta["snapshot_id"],
        source_sha256=source_hash,
        cases=cases,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    reference = build(args.database)
    with args.destination.open("x", encoding="utf-8") as out:
        out.write(json.dumps(reference, indent=2) + "\n")
