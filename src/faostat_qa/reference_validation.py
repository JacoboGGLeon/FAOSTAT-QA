"""Verify frozen source references against SQL and the original CSV records."""

import csv
import hashlib
import io
import json
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path


def verify_ground_truth(root, archives):
    root = Path(root)
    manifest = json.loads((root / "manifest.json").read_text())
    gold = json.loads((root / "golden.json").read_text())
    for name, sha in json.loads((root / "checksums.json").read_text()).items():
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != sha:
            raise ValueError("Artifact hash mismatch: " + name)
    expected = {}
    with closing(
        sqlite3.connect(
            (root / "source.sqlite").resolve().as_uri() + "?mode=ro", uri=True
        )
    ) as db:
        db.row_factory = sqlite3.Row
        assert (
            db.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
            == manifest["counts"]["observations"]
        )
        for case in gold["cases"]:
            rows = [dict(r) for r in db.execute(case["evidence_sql"])]
            assert rows == case["source_evidence_rows"], case["case_id"]
            if case["expected_action"] == "answer":
                assert rows == case["expected_rows"] and rows
            if case["expected_action"] == "clarify":
                assert (
                    len(case["candidate_series"]) > 1
                    and not case["expected_series"]
                    and case["reference_response"]["clarification"]
                )
            if case["expected_action"] == "missing_observation":
                assert (
                    not rows
                    and case["expected_series"]
                    and case["verified_series_evidence"]
                )
                assert set(case["expected_contexts"]) == {
                    r["table_code"] for r in case["verified_series_evidence"]
                }
            for r in (*case["source_evidence_rows"], *case["verified_series_evidence"]):
                expected[
                    (r["source_file_id"], r["archive_member"], r["row_number"])
                ] = r
    verified = 0
    for path in map(Path, archives):
        h = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                h.update(block)
        sha = h.hexdigest()
        source = next(s for s in manifest["sources"] if s["sha256"] == sha)
        with zipfile.ZipFile(path) as archive:
            member = source["archive_member"]
            with archive.open(member) as stream:
                for number, row in enumerate(
                    csv.DictReader(
                        io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")
                    ),
                    1,
                ):
                    key = (sha, member, number)
                    if key not in expected:
                        continue
                    reference = expected[key]
                    pairs = {
                        "area_code": "Area Code",
                        "area": "Area",
                        "item_code": "Item Code",
                        "item": "Item",
                        "element_code": "Element Code",
                        "element": "Element",
                        "unit": "Unit",
                    }
                    for field, column in pairs.items():
                        assert reference[field] == row[column], (key, field)
                    assert reference["year"] == int(row["Year"]) and reference[
                        "value"
                    ] == (row["Value"] or None)
                    for field, column in [
                        ("source_code", "Source Code"),
                        ("source", "Source"),
                        ("flag", "Flag"),
                        ("note", "Note"),
                    ]:
                        assert reference[field] == row.get(column, ""), (key, field)
                    verified += 1
    assert verified == len(expected)
    return {
        "passed": True,
        "cases_checked": len(gold["cases"]),
        "distinct_source_records_rechecked": verified,
        "artifact_hashes_verified": True,
        "reference_sql_reexecuted": True,
        "independent_of_hkb": True,
        "external_human_adjudication": False,
    }
