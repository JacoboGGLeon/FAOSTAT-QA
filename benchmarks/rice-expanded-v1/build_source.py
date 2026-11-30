"""Build a benchmark snapshot of pinned rice rows and five local FAOSTAT slices."""

import argparse
import csv
import io
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from zipfile import ZipFile

from faostat_qa.ground_truth import COLUMNS, digest
from faostat_qa.recovered_sql_campaign import filehash

BASE = Path("runs/ground-truth-004/source.sqlite")
YEARS = {2019, 2020, 2021}
ADDITIONS = (
    ("QCL", "Production_Crops_Livestock", "Item", "Item Code", "27"),
    ("AUX-DEFLATORS", "Deflators", "Item", "Item Code", None),
    ("AUX-LAND", "Environment_LandUse", "Item", "Item Code", None),
    ("AUX-POPULATION", "Population", "Item", "Item Code", None),
    (
        "AUX-TEMPERATURE",
        "Environment_Temperature_change",
        "Months",
        "Months Code",
        None,
    ),
)


def source_records(stream, table, member, zip_hash, item, code, selected):
    for row_number, row in enumerate(csv.DictReader(stream), 1):
        if selected is not None and row[code] != selected:
            continue
        year = int(row["Year"])
        if year not in YEARS:
            continue
        # FAOSTAT's tonnes label and the rice policy's t denote the same unit.
        unit = "t" if table == "QCL" and row["Unit"] == "tonnes" else row["Unit"]
        identity = dict(
            table_code=table,
            area_code=row["Area Code"],
            item_code=row[code],
            element_code=row["Element Code"],
            unit=unit,
            source_code=row.get("Source Code", ""),
        )
        record = dict(
            **identity,
            area=row["Area"],
            item=row[item],
            element=row["Element"],
            source=row.get("Source", ""),
            year=year,
            value=row["Value"] or None,
            flag=row.get("Flag", ""),
            note=row.get("Note", ""),
            series_id=digest(identity),
            row_id=digest([zip_hash, member, row_number]),
            source_file_id=zip_hash,
            archive_member=member,
            row_number=row_number,
        )
        yield tuple(record[key] for key in COLUMNS)


def build(downloads, destination):
    baseline_hash = filehash(BASE)
    if (
        baseline_hash
        != json.loads((BASE.parent / "checksums.json").read_text())[BASE.name]
    ):
        raise ValueError("Pinned source differs from its checksum")
    destination.mkdir(parents=True, exist_ok=False)
    database = destination / "source.sqlite"
    shutil_source(BASE, database)
    added = []
    with closing(sqlite3.connect(database)) as db, db:
        insert = (
            "INSERT INTO observations VALUES (" + ",".join("?" for _ in COLUMNS) + ")"
        )
        for table, stem, item, code, selected in ADDITIONS:
            suffix = " (5)" if table == "QCL" else ""
            path = downloads / f"{stem}_E_All_Data_(Normalized){suffix}.zip"
            sha = filehash(path)
            with ZipFile(path) as zip_file:
                member = max(
                    (
                        info
                        for info in zip_file.infolist()
                        if info.filename.lower().endswith(".csv")
                    ),
                    key=lambda info: info.file_size,
                ).filename
                before = db.total_changes
                with io.TextIOWrapper(
                    zip_file.open(member), encoding="cp1252", newline=""
                ) as stream:
                    db.executemany(
                        insert,
                        source_records(
                            stream, table, member, sha, item, code, selected
                        ),
                    )
            count = db.total_changes - before
            if count == 0:
                raise ValueError(f"No imported rows for {table}")
            added.append(
                dict(
                    table_code=table,
                    filename=path.name,
                    sha256=sha,
                    archive_member=member,
                    encoding="cp1252",
                    item_code_filter=selected,
                    years=sorted(YEARS),
                    rows=count,
                )
            )
        counts = {
            table: dict(rows=rows, series=series)
            for table, rows, series in db.execute(
                "SELECT table_code,count(*),count(DISTINCT series_id) FROM observations GROUP BY table_code"
            )
        }
    manifest = dict(
        snapshot_id="rice-expanded-v1:" + digest([baseline_hash, added]),
        baseline_source_sha256=baseline_hash,
        added_archives=added,
        source_sha256=filehash(database),
        table_counts=counts,
        unit_normalization={"QCL": {"tonnes": "t"}},
    )
    (destination / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    (destination / "checksums.json").write_text(
        json.dumps({"source.sqlite": manifest["source_sha256"]}, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


def shutil_source(source, destination):
    # Copy the immutable, hash-checked SQLite snapshot byte for byte.
    from shutil import copyfile

    copyfile(source, destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("downloads", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.downloads, args.destination), indent=2))
