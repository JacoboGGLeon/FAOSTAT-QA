"""Exact, metadata-filtered vector search using SQLite and sqlite-vec."""

import math
import sqlite3
from contextlib import closing
from pathlib import Path

import sqlite_vec


class SQLiteVecIndex:
    def __init__(
        self, path: Path, dimensions: int, snapshot_id: str, model_digest: str
    ):
        if dimensions <= 0 or not snapshot_id or not model_digest:
            raise ValueError("Pin dimensions, snapshot, and embedding model digest")
        self.path = Path(path)
        self.dimensions = dimensions
        with self.connection() as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS vector_profile(id INTEGER PRIMARY KEY CHECK(id=1), dimensions INTEGER,snapshot_id TEXT,model_digest TEXT)"
            )
            db.execute(
                "INSERT OR IGNORE INTO vector_profile VALUES (1,?,?,?)",
                (dimensions, snapshot_id, model_digest),
            )
            if db.execute(
                "SELECT dimensions,snapshot_id,model_digest FROM vector_profile WHERE id=1"
            ).fetchone() != (dimensions, snapshot_id, model_digest):
                raise ValueError("Vector profile mismatch")
            db.execute(
                "CREATE TABLE IF NOT EXISTS vectors(series_key TEXT PRIMARY KEY,context TEXT NOT NULL,embedding BLOB NOT NULL)"
            )

    def connection(self):
        from contextlib import contextmanager

        @contextmanager
        def opened():
            with closing(sqlite3.connect(self.path)) as db:
                db.enable_load_extension(True)
                try:
                    sqlite_vec.load(db)
                finally:
                    db.enable_load_extension(False)
                yield db

        return opened()

    def encode(self, vector):
        if (
            len(vector) != self.dimensions
            or not all(math.isfinite(x) for x in vector)
            or not any(vector)
        ):
            raise ValueError("Expected finite, nonzero vector with pinned dimensions")
        return sqlite_vec.serialize_float32(vector)

    def add(self, series_key: str, context: str, vector):
        with self.connection() as db, db:
            db.execute(
                "INSERT INTO vectors VALUES (?,?,?)",
                (series_key, context, self.encode(vector)),
            )

    def search(
        self,
        vector,
        k: int = 10,
        contexts: tuple[str, ...] = (),
        allowed_keys: tuple[str, ...] | None = None,
    ):
        if k <= 0:
            raise ValueError("k must be positive")
        clauses = []
        parameters = []
        if contexts:
            clauses.append("context IN (" + ",".join("?" for _ in contexts) + ")")
            parameters.extend(contexts)
        if allowed_keys is not None:
            if not allowed_keys:
                return []
            clauses.append(
                "series_key IN (" + ",".join("?" for _ in allowed_keys) + ")"
            )
            parameters.extend(allowed_keys)
        sql = "SELECT series_key,vec_distance_cosine(embedding,?) AS distance FROM vectors"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY distance,series_key LIMIT ?"
        with self.connection() as db:
            return [
                {"series_key": key, "distance": distance}
                for key, distance in db.execute(
                    sql, (self.encode(vector), *parameters, k)
                )
            ]
