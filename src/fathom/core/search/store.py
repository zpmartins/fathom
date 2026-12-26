"""SQLite vector store: sqlite-vec for vectors, FTS5 for keywords."""

from __future__ import annotations

import json
import re
import sqlite3
import struct
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import sqlite_vec

from fathom.core.search.chunks import Chunk
from fathom.core.text import fold

SCHEMA_VERSION = "3"  # 3: chunks.communities (F-023)
_TOKEN_RE = re.compile(r"\w+")
_COLS = (
    "id, key, path, layer, type, title, heading, text, initiatives, platforms, "
    "people, date, hash, communities"
)


@dataclass
class Hit:
    chunk: Chunk
    score: float  # higher is better


class VectorStore(Protocol):
    def meta(self) -> dict: ...
    def reset(self, model_id: str, dim: int) -> None: ...
    def stored(self) -> dict[str, dict[str, bytes]]: ...
    def signatures(self) -> dict[str, set[tuple]]: ...
    def replace_path(
        self, path: str, chunks: list[Chunk], vectors: list[list[float]]
    ) -> None: ...
    def delete_paths(self, paths: Iterable[str]) -> None: ...
    def keyword(self, query: str, k: int) -> list[Hit]: ...
    def nearest(
        self, vector: list[float], k: int, exclude_path: str | None = None
    ) -> list[Hit]: ...
    def page_vectors(self, path: str) -> list[list[float]]: ...
    def count(self) -> int: ...
    def close(self) -> None: ...


def unpack(blob: bytes) -> list[float]:
    return list(struct.unpack(f"{len(blob) // 4}f", blob))


def _chunk(row: tuple) -> Chunk:
    return Chunk(
        key=row[1],
        path=row[2],
        layer=row[3],
        type=row[4],
        title=row[5],
        heading=row[6],
        text=row[7],
        initiatives=tuple(json.loads(row[8])),
        platforms=tuple(json.loads(row[9])),
        people=tuple(json.loads(row[10])),
        date=row[11],
        hash=row[12],
        communities=tuple(json.loads(row[13] or "[]")),
    )


class SqliteVecStore:
    def __init__(self, db_path: Path) -> None:
        db_path = Path(db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.enable_load_extension(True)
        try:
            sqlite_vec.load(self._conn)
        finally:
            self._conn.enable_load_extension(False)

    def _exists(self, table: str) -> bool:
        row = self._conn.execute(
            "select 1 from sqlite_master where name = ?", (table,)
        ).fetchone()
        return row is not None

    def meta(self) -> dict:
        if not self._exists("meta"):
            return {}
        return dict(self._conn.execute("select key, value from meta"))

    def reset(self, model_id: str, dim: int) -> None:
        dim = int(dim)
        c = self._conn
        with c:
            for t in ("vec", "fts", "chunks", "meta"):
                c.execute(f"drop table if exists {t}")  # fixed names, no user input
            c.execute("create table meta(key text primary key, value text)")
            c.execute(
                "create table chunks(id integer primary key, key text unique, "
                "path text, layer text, type text, title text, heading text, "
                "text text, initiatives text, platforms text, people text, "
                "date text, hash text, communities text)"
            )
            c.execute("create index chunks_path on chunks(path)")
            c.execute(
                "create virtual table fts using fts5(text, "
                "tokenize='unicode61 remove_diacritics 2')"
            )
            c.execute(
                f"create virtual table vec using vec0(chunk_id integer primary key, "
                f"embedding float[{dim}] distance_metric=cosine)"
            )
            c.executemany(
                "insert into meta values (?, ?)",
                [
                    ("model_id", model_id),
                    ("dim", str(dim)),
                    ("schema", SCHEMA_VERSION),
                ],
            )

    def stored(self) -> dict[str, dict[str, bytes]]:
        out: dict[str, dict[str, bytes]] = {}
        if not self._exists("chunks"):
            return out
        rows = self._conn.execute(
            "select c.path, c.hash, v.embedding from chunks c "
            "join vec v on v.chunk_id = c.id"
        )
        for path, h, blob in rows:
            out.setdefault(path, {})[h] = bytes(blob)
        return out

    def signatures(self) -> dict[str, set[tuple]]:
        """Per path: (key, hash, type, title, initiatives, platforms,
        communities, people, date) of each chunk."""
        out: dict[str, set[tuple]] = {}
        if not self._exists("chunks"):
            return out
        rows = self._conn.execute(
            "select path, key, hash, type, title, initiatives, platforms, "
            "communities, people, date from chunks"
        )
        for row in rows:
            path, key, h, typ, title, initiatives, platforms = row[:7]
            communities, people, date = row[7:]
            out.setdefault(path, set()).add(
                (
                    key,
                    h,
                    typ,
                    title,
                    tuple(json.loads(initiatives)),
                    tuple(json.loads(platforms)),
                    tuple(json.loads(communities or "[]")),
                    tuple(json.loads(people)),
                    date,
                )
            )
        return out

    def _delete_path(self, path: str) -> None:
        c = self._conn
        ids = [r[0] for r in c.execute("select id from chunks where path = ?", (path,))]
        for i in ids:
            c.execute("delete from vec where chunk_id = ?", (i,))
            c.execute("delete from fts where rowid = ?", (i,))
        c.execute("delete from chunks where path = ?", (path,))

    def replace_path(
        self, path: str, chunks: list[Chunk], vectors: list[list[float]]
    ) -> None:
        if len(chunks) != len(vectors):
            raise ValueError("chunks and vectors differ in length")
        c = self._conn
        with c:  # one transaction: all or nothing
            self._delete_path(path)
            for ch, vec in zip(chunks, vectors, strict=True):
                cur = c.execute(
                    f"insert into chunks({_COLS}) values (null,?,?,?,?,?,?,?,?,?,?,?,?,?)",  # noqa: S608 (column list is a constant; values are bound)
                    (
                        ch.key,
                        ch.path,
                        ch.layer,
                        ch.type,
                        ch.title,
                        ch.heading,
                        ch.text,
                        json.dumps(list(ch.initiatives)),
                        json.dumps(list(ch.platforms)),
                        json.dumps(list(ch.people)),
                        ch.date,
                        ch.hash,
                        json.dumps(list(ch.communities)),
                    ),
                )
                rid = cur.lastrowid
                c.execute(
                    "insert into fts(rowid, text) values (?, ?)", (rid, fold(ch.text))
                )
                c.execute(
                    "insert into vec(chunk_id, embedding) values (?, ?)",
                    (rid, sqlite_vec.serialize_float32([float(x) for x in vec])),
                )

    def delete_paths(self, paths: Iterable[str]) -> None:
        with self._conn:
            for p in paths:
                self._delete_path(p)

    def keyword(self, query: str, k: int) -> list[Hit]:
        tokens = _TOKEN_RE.findall(fold(query))
        if not tokens or not self._exists("fts"):
            return []
        match = " OR ".join(f'"{t}"' for t in tokens)
        rows = self._conn.execute(
            f"select {', '.join('c.' + x.strip() for x in _COLS.split(','))}, "  # noqa: S608 (column list is a constant; values are bound)
            "bm25(fts) as s from fts join chunks c on c.id = fts.rowid "
            "where fts match ? order by s limit ?",
            (match, k),
        ).fetchall()
        return [Hit(_chunk(r), -r[14]) for r in rows]

    def nearest(
        self, vector: list[float], k: int, exclude_path: str | None = None
    ) -> list[Hit]:
        if not self._exists("vec"):
            return []
        fetch = k
        if exclude_path is not None:
            fetch += self._conn.execute(
                "select count(*) from chunks where path = ?", (exclude_path,)
            ).fetchone()[0]
        if fetch <= 0:
            return []
        rows = self._conn.execute(
            "select chunk_id, distance from vec where embedding match ? and k = ? "
            "order by distance",
            (sqlite_vec.serialize_float32([float(x) for x in vector]), fetch),
        ).fetchall()
        hits: list[Hit] = []
        for cid, dist in rows:
            row = self._conn.execute(
                f"select {_COLS} from chunks where id = ?", (cid,)  # noqa: S608 (column list is a constant; values are bound)
            ).fetchone()
            if row is None or row[2] == exclude_path:
                continue
            hits.append(Hit(_chunk(row), 1.0 - dist))
            if len(hits) == k:
                break
        return hits

    def page_vectors(self, path: str) -> list[list[float]]:
        if not self._exists("chunks"):
            return []
        rows = self._conn.execute(
            "select v.embedding from chunks c join vec v on v.chunk_id = c.id "
            "where c.path = ? order by c.id",
            (path,),
        )
        return [unpack(bytes(r[0])) for r in rows]

    def count(self) -> int:
        if not self._exists("chunks"):
            return 0
        return self._conn.execute("select count(*) from chunks").fetchone()[0]

    def close(self) -> None:
        self._conn.close()
