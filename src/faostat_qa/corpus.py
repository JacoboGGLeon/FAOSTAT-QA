from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .contracts import Observation, SeriesCard
from .store import create_database


def import_hkb_v2(snapshot: Path, destination: Path):
    """Import the shared canonical snapshot; both retrieval methods use these rows."""
    snapshot = Path(snapshot)
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("schema_version") != "2.0":
        raise ValueError("Expected evidence-preserving HKB schema 2.0")
    data = snapshot / "artifacts/data"
    for filename in ("DOMAIN.jsonl", "SERIES.jsonl", "RECORDS.jsonl"):
        info = manifest["files"][filename]
        path = data / filename
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        if path.stat().st_size != info["bytes"] or digest.hexdigest() != info["sha256"]:
            raise ValueError("Snapshot checksum mismatch: " + filename)

    def entries(name):
        with (data / name).open(encoding="utf-8") as stream:
            for line in stream:
                yield json.loads(line)

    domains = {
        row["identity"]["domain_key"]: row["dims"]["Table_code"]
        for row in entries("DOMAIN.jsonl")
    }
    cards = []
    domain_by_series = {}
    for row in entries("SERIES.jsonl"):
        dims = row["dims"]
        identity = row["identity"]
        domain_by_series[identity["series_key"]] = identity["domain_key"]
        cards.append(
            SeriesCard(
                series_key=identity["series_key"],
                context=domains[identity["domain_key"]],
                area_code=dims["Area_code"],
                item=dims["Item"],
                element=dims["Element"],
                unit=dims["Unit"],
                source_code=dims.get("Source_code") or None,
                metadata=dims,
            )
        )

    def observations():
        for row in entries("RECORDS.jsonl"):
            identity = row["identity"]
            if (
                row.get("schema_version") != "2.0"
                or row.get("kind") != "observation"
                or row["snapshot_id"] != manifest["snapshot_id"]
            ):
                raise ValueError("Mixed or invalid observation schema/snapshot")
            if domain_by_series.get(identity["series_key"]) != identity["domain_key"]:
                raise ValueError("Observation domain/series mismatch")
            yield Observation(
                observation_id=row["observation_id"],
                series_key=identity["series_key"],
                year=row["Year"],
                value=row["Value"],
                flag=row["Flag"],
                note=row["Note"],
                status=row["status"],
                provenance=tuple(row["provenance"]),
            )

    create_database(destination, manifest["snapshot_id"], cards, observations())
    return {
        "snapshot_id": manifest["snapshot_id"],
        "series": len(cards),
        "reference_status": "pending_independent_validation",
    }
