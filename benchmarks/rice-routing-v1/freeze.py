"""Freeze source predicates before running either retrieval method.

From the repository root, run with the project interpreter:
    python benchmarks/rice-routing-v1/freeze.py
"""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from faostat_qa.recovered_sql_campaign import filehash

ROOT = Path(__file__).resolve().parent
SOURCE = Path("runs/ground-truth-004/source.sqlite")
SOURCE_MANIFEST = SOURCE.parent / "checksums.json"
PARENT = Path("benchmarks/rice-v1/golden.json")
PAIR_SPECS = (
    ("brazil", "Brazil", "21", [2020], "FAO TIER 1", "432", "gross"),
    ("thailand", "Thailand", "216", [2019], "FAO TIER 1", "434", "per capita"),
    ("japan", "Japan", "110", [2020], "UNFCCC", "432", "gross"),
    ("indonesia", "Indonesia", "101", [2019, 2020], "FAO TIER 1", "432", "gross"),
)


def build():
    checksums = json.loads(SOURCE_MANIFEST.read_text())
    source_hash = filehash(SOURCE)
    if checksums[SOURCE.name] != source_hash:
        raise ValueError("Unexpected source snapshot hash")
    cases = []
    with closing(
        sqlite3.connect(SOURCE.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row

        def add(case_id, question, area, years, measures, action, group):
            series = []
            rows = []
            predicates = []
            for table, element, source in measures:
                predicate = "area_code=? AND table_code=? AND element_code=?"
                bindings = [area, table, element]
                if source is not None:
                    predicate += " AND source=?"
                    bindings.append(source)
                predicates.append({"where": predicate, "parameters": bindings})
                ids = db.execute(
                    f"SELECT DISTINCT series_id FROM observations WHERE {predicate}",
                    bindings,
                ).fetchall()
                series.extend(row["series_id"] for row in ids)
                if action != "clarify":
                    for year in years:
                        rows.extend(
                            dict(r)
                            for r in db.execute(
                                f"SELECT row_id,series_id,year,value FROM observations WHERE {predicate} AND year=?",
                                [*bindings, year],
                            )
                        )
            cardinality = len(measures) if action != "clarify" else 2
            if len(set(series)) != cardinality:
                raise ValueError(f"Unexpected series cardinality in {case_id}")
            if len(rows) != (len(series) * len(years) if action == "answer" else 0):
                raise ValueError(f"Unexpected row cardinality in {case_id}")
            cases.append(
                dict(
                    case_id=case_id,
                    question=question,
                    expected_action=action,
                    expected_series=sorted(series) if action != "clarify" else [],
                    candidate_series=sorted(series),
                    expected_rows=sorted(rows, key=lambda r: r["row_id"]),
                    unresolved_measures=[],
                    group=group,
                    reference_years=years,
                    source_predicates=predicates,
                )
            )

        for key, name, area, years, source, index_code, index_label in PAIR_SPECS:
            date = " and ".join(map(str, years))
            for wording, emission in (
                ("explicit", "CH4 emissions"),
                ("synonym", "methane"),
            ):
                question = (
                    f"For {date}, report {name}'s rice {emission} in kt using {source} "
                    f"and its {index_label} production index."
                )
                add(
                    f"{key}-{wording}",
                    question,
                    area,
                    years,
                    [("GT", "7225", source), ("QI", index_code, "")],
                    "answer",
                    key,
                )

        add(
            "japan-source-ambiguity",
            "What were Japan's rice methane emissions in kt in 2020?",
            "110",
            [2020],
            [("GT", "7225", None)],
            "clarify",
            "control",
        )
        add(
            "thailand-missing-year",
            "What was Thailand's rice gross production index in 1800?",
            "216",
            [1800],
            [("QI", "432", "")],
            "missing_observation",
            "control",
        )
    return dict(
        version="rice-routing-v1",
        source_snapshot_id=json.loads(PARENT.read_text())["source_snapshot_id"],
        source_sha256=source_hash,
        cases=cases,
    )


if __name__ == "__main__":
    with (ROOT / "golden.json").open("x", encoding="utf-8") as output:
        output.write(json.dumps(build(), indent=2) + "\n")
