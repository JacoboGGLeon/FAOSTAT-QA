"""Method-independent source ground truth and frozen rice golden cases."""

import csv
import hashlib
import io
import json
import sqlite3
import zipfile
from contextlib import closing
from decimal import Decimal
from pathlib import Path

COLUMNS = (
    "table_code",
    "area_code",
    "area",
    "item_code",
    "item",
    "element_code",
    "element",
    "unit",
    "source_code",
    "source",
    "year",
    "value",
    "flag",
    "note",
    "series_id",
    "row_id",
    "source_file_id",
    "archive_member",
    "row_number",
)


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode()
    ).hexdigest()


def build_ground_truth(gt_zip, qi_zip, destination):
    root = Path(destination)
    root.mkdir(parents=True, exist_ok=False)
    sources = []
    count = 0
    with closing(sqlite3.connect(root / "source.sqlite")) as db, db:
        db.execute(
            "CREATE TABLE observations ("
            + ",".join(
                name + (" INTEGER" if name in ("year", "row_number") else " TEXT")
                for name in COLUMNS
            )
            + ", PRIMARY KEY(row_id))"
        )
        for table, path in [("GT", Path(gt_zip)), ("QI", Path(qi_zip))]:
            hasher = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    hasher.update(block)
            sha = hasher.hexdigest()
            with zipfile.ZipFile(path) as archive:
                member = max(
                    (
                        i
                        for i in archive.infolist()
                        if i.filename.lower().endswith(".csv")
                    ),
                    key=lambda i: i.file_size,
                ).filename
                fields = None
                selected = 0
                total = 0
                with archive.open(member) as stream:
                    reader = csv.DictReader(
                        io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")
                    )
                    fields = reader.fieldnames
                    for number, row in enumerate(reader, 1):
                        total += 1
                        if row["Item"] not in ("Rice", "Rice Cultivation"):
                            continue
                        year = int(row["Year"])
                        value = row["Value"] or None
                        if value is not None and not Decimal(value).is_finite():
                            raise ValueError("Nonfinite source value")
                        identity = {
                            "table_code": table,
                            "area_code": row["Area Code"],
                            "item_code": row["Item Code"],
                            "element_code": row["Element Code"],
                            "unit": row["Unit"],
                            "source_code": row.get("Source Code", ""),
                        }
                        record = {
                            **identity,
                            "area": row["Area"],
                            "item": row["Item"],
                            "element": row["Element"],
                            "source": row.get("Source", ""),
                            "year": year,
                            "value": value,
                            "flag": row.get("Flag", ""),
                            "note": row.get("Note", ""),
                            "series_id": digest(identity),
                            "row_id": digest([sha, member, number]),
                            "source_file_id": sha,
                            "archive_member": member,
                            "row_number": number,
                        }
                        db.execute(
                            "INSERT INTO observations VALUES ("
                            + ",".join("?" for _ in COLUMNS)
                            + ")",
                            tuple(record[k] for k in COLUMNS),
                        )
                        selected += 1
                        count += 1
                sources.append(
                    {
                        "table_code": table,
                        "filename": path.name,
                        "sha256": sha,
                        "archive_member": member,
                        "columns": fields,
                        "source_rows": total,
                        "selected_rows": selected,
                        "url": "https://bulks-faostat.fao.org/production/"
                        + (
                            "Emissions_Totals_E_All_Data_(Normalized).zip"
                            if table == "GT"
                            else "Production_Indices_E_All_Data_(Normalized).zip"
                        ),
                    }
                )
        db.execute(
            "CREATE INDEX lookup ON observations(table_code,area_code,element_code,source_code,year)"
        )
        db.row_factory = sqlite3.Row
        snapshot = "source-rice:" + digest(sources)
        cases = []
        base = "table_code='GT' AND area_code='138' AND element_code='7225' AND source_code='3050'"
        definitions = [
            (
                "exact-methane",
                "What were Mexico's rice cultivation CH4 emissions in 2020, in kt, using FAO TIER 1?",
                base + " AND year=2020",
                "answer",
                "exact",
                "selection",
            ),
            (
                "exact-index",
                "What was Mexico's gross rice production index in 2020 (2014-2016 = 100)?",
                "table_code='QI' AND area_code='138' AND element_code='432' AND year=2020",
                "answer",
                "exact",
                "selection",
            ),
            (
                "multi-country",
                "Report rice cultivation CH4 emissions for India and Mexico in 2020, in kt, using FAO TIER 1.",
                "table_code='GT' AND area_code IN ('100','138') AND element_code='7225' AND source_code='3050' AND year=2020",
                "answer",
                "multiple-entities",
                "selection",
            ),
            (
                "multi-year",
                "Report Mexico's rice cultivation CH4 emissions for 2019 and 2020, in kt, using FAO TIER 1.",
                base + " AND year IN (2019,2020)",
                "answer",
                "exact",
                "selection",
            ),
            (
                "multi-context",
                "Report Mexico's 2020 rice cultivation CH4 emissions (kt, FAO TIER 1) and gross rice production index (2014-2016 = 100). Keep the measures separate.",
                "area_code='138' AND year=2020 AND ((table_code='GT' AND element_code='7225' AND source_code='3050') OR (table_code='QI' AND element_code='432'))",
                "answer",
                "multiple-contexts",
                "selection",
            ),
            (
                "ambiguous-emissions",
                "What were Mexico's rice emissions in 2020, in kt, using FAO TIER 1?",
                "table_code='GT' AND area_code='138' AND year=2020 AND source_code='3050'",
                "clarify",
                "ambiguous-measure",
                "not-applicable",
            ),
            (
                "ambiguous-index",
                "What was Mexico's rice production index in 2020?",
                "table_code='QI' AND area_code='138' AND year=2020",
                "clarify",
                "ambiguous-measure",
                "not-applicable",
            ),
            (
                "missing-year",
                "What were Mexico's rice cultivation CH4 emissions in 1800, in kt, using FAO TIER 1?",
                base + " AND year=1800",
                "missing_observation",
                "no-data",
                "selection",
            ),
            (
                "unavailable-unit",
                "What were Mexico's rice cultivation CH4 emissions in USD in 2020, using FAO TIER 1?",
                base + " AND year=2020 AND unit='USD'",
                "unresolved_series",
                "incompatible-unit",
                "selection",
            ),
            (
                "unavailable-measure",
                "Compare Mexico's rice production volume (t), production value (USD), and CH4 emissions (kt, FAO TIER 1) in 2020 using this snapshot.",
                base + " AND year=2020",
                "incomplete",
                "unsupported-measure",
                "not-applicable",
            ),
        ]
        for name, question, where, action, difficulty, complexity in definitions:
            sql = (
                "SELECT * FROM observations WHERE "
                + where
                + " ORDER BY table_code,series_id,year,row_id"
            )
            rows = [dict(row) for row in db.execute(sql)]
            if action == "answer" and not rows:
                raise ValueError("Expected positive source evidence for " + name)
            if action in ("missing_observation", "unresolved_series") and rows:
                raise ValueError("Expected absence for " + name)
            candidates = sorted({row["series_id"] for row in rows})
            expected_rows = rows if action in ("answer", "incomplete") else []
            verified_identity_rows = rows
            if action == "missing_observation":
                verified_identity_rows = [
                    dict(r)
                    for r in db.execute(
                        "SELECT * FROM observations WHERE "
                        + base
                        + " ORDER BY year DESC LIMIT 1"
                    )
                ]
                candidates = sorted({r["series_id"] for r in verified_identity_rows})
            if action == "missing_observation":
                assert (
                    db.execute(
                        "SELECT COUNT(*) FROM observations WHERE " + base
                    ).fetchone()[0]
                    > 0
                )
            cases.append(
                {
                    "case_id": name,
                    "language": "en-US",
                    "question": question,
                    "source_snapshot_id": snapshot,
                    "expected_action": action,
                    "retrieval_difficulty": difficulty,
                    "sql_complexity": complexity,
                    "evidence_sql": sql,
                    "reference_sql": sql
                    if action in ("answer", "missing_observation", "unresolved_series")
                    else None,
                    "candidate_series": candidates,
                    "expected_series": candidates
                    if action in ("answer", "incomplete", "missing_observation")
                    else [],
                    "expected_contexts": sorted(
                        {r["table_code"] for r in verified_identity_rows}
                    ),
                    "expected_rows": expected_rows,
                    "verified_series_evidence": verified_identity_rows
                    if action == "missing_observation"
                    else [],
                    "candidate_contexts": sorted(
                        {r["table_code"] for r in verified_identity_rows}
                    ),
                    "unresolved_measures": ["production_volume", "production_value"]
                    if action == "incomplete"
                    else [],
                    "source_evidence_rows": rows,
                    "reference_response": {
                        "action": action,
                        "observations": expected_rows,
                        "clarification": (
                            "Specify the emission element: CH4, CO2eq (AR5), or CO2eq from CH4 (AR5)."
                            if name == "ambiguous-emissions"
                            else "Specify gross production index or gross per capita production index."
                            if name == "ambiguous-index"
                            else None
                        ),
                        "scope": "Only the audited GT/QI rice snapshot; missing here does not mean missing from all FAOSTAT.",
                        "limitations": (
                            [
                                "Production volume and value are not provided by these GT/QI rice tables. Do not exclude Mexico or substitute a production index for volume/value."
                            ]
                            if action == "incomplete"
                            else []
                        ),
                    },
                }
            )
        raw = root / "observations.jsonl"
        with raw.open("w", encoding="utf-8") as stream:
            for row in db.execute(
                "SELECT * FROM observations ORDER BY table_code,series_id,year,row_id"
            ):
                stream.write(json.dumps(dict(row), ensure_ascii=False) + "\n")
        series_count = db.execute(
            "SELECT COUNT(DISTINCT series_id) FROM observations"
        ).fetchone()[0]
        coverage = [
            dict(r)
            for r in db.execute(
                "SELECT table_code,area_code,area,element_code,element,unit,source_code,MIN(year) AS year_min,MAX(year) AS year_max,COUNT(*) AS observations FROM observations GROUP BY table_code,area_code,element_code,unit,source_code ORDER BY table_code,area_code,element_code,source_code"
            )
        ]
    (root / "golden.json").write_text(
        json.dumps(
            {
                "schema_version": "golden-1",
                "status": "source-grounded initial reference; not independently human-adjudicated",
                "source_snapshot_id": snapshot,
                "policy": {
                    "ambiguity": "Clarify when one requested measure has multiple possible element identities.",
                    "coverage": "Require every requested entity/year/measure. Never silently exclude a country.",
                    "units": "No implicit conversion. Blank QI unit is preserved; the index base is in the element label.",
                    "reference_independence": "Built directly from original CSVs using separate source SQL, never from HKB outputs or model answers.",
                },
                "cases": cases,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (root / "coverage.json").write_text(
        json.dumps(coverage, indent=2), encoding="utf-8"
    )
    manifest = {
        "schema_version": "source-ground-truth-1",
        "snapshot_id": snapshot,
        "scope": "All Rice / Rice Cultivation rows in the supplied GT/QI archives",
        "sources": sources,
        "counts": {"observations": count, "series": series_count, "cases": len(cases)},
        "independent_validation": "Independent of HKB representation; not an independently sourced FAOSTAT edition or external human review. Zenodo equivalence is unverified.",
    }
    (root / "manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    (root / "checksums.json").write_text(
        json.dumps(
            {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in root.iterdir()
                if p.is_file()
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return manifest
