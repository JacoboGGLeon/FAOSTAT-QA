from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from .contracts import Execution, Observation, SeriesCard, SQLPlan


def create_database(path: Path, snapshot_id: str, cards, observations):
    """Create a new snapshot. Existing databases are never overwritten."""
    path = Path(path)
    with path.open("xb"):
        pass
    try:
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""PRAGMA foreign_keys=ON;
            CREATE TABLE metadata(snapshot_id TEXT NOT NULL);
            CREATE TABLE series(series_key TEXT PRIMARY KEY, card TEXT NOT NULL);
            CREATE TABLE observations(observation_id TEXT PRIMARY KEY, series_key TEXT NOT NULL REFERENCES series(series_key), year INTEGER NOT NULL, row_json TEXT NOT NULL);
            CREATE INDEX observation_lookup ON observations(series_key,year);""")
            db.execute("INSERT INTO metadata VALUES (?)", (snapshot_id,))
            for card in cards:
                card = SeriesCard.model_validate(card)
                db.execute(
                    "INSERT INTO series VALUES (?,?)",
                    (card.series_key, card.model_dump_json()),
                )
            for row in observations:
                row = Observation.model_validate(row)
                db.execute(
                    "INSERT INTO observations VALUES (?,?,?,?)",
                    (
                        row.observation_id,
                        row.series_key,
                        row.year,
                        row.model_dump_json(),
                    ),
                )
    except BaseException:
        path.unlink(missing_ok=True)
        raise


class SQLiteObservationStore:
    def __init__(self, path: Path):
        self.path = Path(path).resolve()
        with self.connection() as db:
            self.snapshot_id = db.execute(
                "SELECT snapshot_id FROM metadata"
            ).fetchone()[0]
            self.cards = tuple(
                SeriesCard.model_validate_json(row[0])
                for row in db.execute("SELECT card FROM series ORDER BY series_key")
            )

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)
        db.execute("PRAGMA query_only=ON")

        def authorize(action, table, column, database, trigger):
            if action in (
                sqlite3.SQLITE_ATTACH,
                sqlite3.SQLITE_DETACH,
                sqlite3.SQLITE_PRAGMA,
            ):
                return sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_READ and table not in (
                "metadata",
                "series",
                "observations",
            ):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        db.set_authorizer(authorize)
        try:
            yield db
        finally:
            db.close()

    def execute(
        self, plan: SQLPlan, keys: tuple[str, ...], years: tuple[int, ...]
    ) -> Execution:
        with self.connection() as db:
            rows = tuple(
                Observation.model_validate_json(row[0])
                for row in db.execute(plan.sql, plan.parameters)
            )
        grouped = {}
        for row in rows:
            grouped.setdefault((row.series_key, row.year), []).append(row)
        missing = tuple(
            (key, year) for key in keys for year in years if (key, year) not in grouped
        )
        conflicts = tuple(
            sorted(
                key
                for key, values in grouped.items()
                if len(values) > 1 or any(r.status == "conflict" for r in values)
            )
        )
        return Execution(
            rows=rows, missing_observations=missing, conflict_periods=conflicts
        )


def build_sql(keys: tuple[str, ...], years: tuple[int, ...]) -> SQLPlan:
    if not keys:
        return SQLPlan(sql="SELECT row_json FROM observations WHERE 0", parameters=())
    if not years:
        raise ValueError("At least one year is required")
    sql = (
        "SELECT row_json FROM observations WHERE series_key IN ("
        + ",".join("?" for _ in keys)
        + ") AND year IN ("
        + ",".join("?" for _ in years)
        + ") ORDER BY series_key,year,observation_id"
    )
    return SQLPlan(sql=sql, parameters=(*keys, *years))
