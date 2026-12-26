"""Incremental indexer, hybrid (vector + keyword) search and related pages."""

from __future__ import annotations

import contextlib
import fcntl
import math
import os
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

from langchain_core.embeddings import Embeddings

from fathom.core.config import FathomConfig
from fathom.core.models import embeddings_for
from fathom.core.search.chunks import Chunk, chunk_document
from fathom.core.search.keyword import PageHit, keyword_search, name_keys
from fathom.core.search.rerank import DEFAULT as DEFAULT_RANK
from fathom.core.search.rerank import RankCfg, rank_cfg, rerank
from fathom.core.search.store import SCHEMA_VERSION, Hit, VectorStore, unpack
from fathom.core.secrets import Secrets
from fathom.core.text import fold, split_page
from fathom.core.vault import Vault

BATCH = 64
MIN_BATCH = 8
SYNC_WAIT_S = 5.0  # how long a turn waits for another sync of the index
RRF_K = 60
_RAW_SUFFIXES = {".md", ".txt", ".vtt"}


@dataclass
class SyncReport:
    files_indexed: int = 0
    files_removed: int = 0
    chunks_embedded: int = 0
    rebuilt: bool = False
    error: str | None = None


@dataclass
class SearchResult:
    hits: list[PageHit]
    mode: Literal["hybrid", "keyword"]
    note: str | None = None


def _one_line(e: BaseException) -> str:
    msg = " ".join(str(e).split())
    return f"{type(e).__name__}: {msg}" if msg else type(e).__name__


def _signature(c: Chunk) -> tuple:
    return (
        c.key,
        c.hash,
        c.type,
        c.title,
        c.initiatives,
        c.platforms,
        c.communities,
        c.people,
        c.date,
    )


def _snippet(chunk: Chunk) -> str:
    parts = chunk.text.split("\n", 2)
    section = parts[2] if len(parts) == 3 else chunk.text
    return " ".join(section.split())[:160]


def _cosine(a: list[float], b: list[float]) -> float:
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    if not na or not nb:
        return 0.0
    return sum(x * y for x, y in zip(a, b, strict=True)) / (na * nb)


def _mean(vectors: list[list[float]]) -> list[float]:
    n = len(vectors)
    return [sum(col) / n for col in zip(*vectors, strict=True)]


class Indexer:
    def __init__(
        self,
        vault: Vault,
        store: VectorStore,
        embeddings: Embeddings | None,
        model_id: str | None,
        chunk_chars: int = 2000,
        config_error: str | None = None,
        rank: RankCfg = DEFAULT_RANK,
    ) -> None:
        self.vault = vault
        self.store = store
        self.embeddings = embeddings
        self.model_id = model_id
        self.chunk_chars = chunk_chars
        self.config_error = config_error
        self.rank = rank

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self.store.close()

    # ---- sync -----------------------------------------------------------

    def _files(self) -> list[str]:
        root = self.vault.root
        out: list[str] = []
        wiki = root / "wiki"
        if wiki.is_dir():
            out += [
                p.relative_to(root).as_posix()
                for p in wiki.rglob("*.md")
                if p.is_file() and p.relative_to(root).as_posix() != "wiki/log.md"
            ]
        raw = root / "raw"
        if raw.is_dir():
            out += [
                p.relative_to(root).as_posix()
                for p in raw.rglob("*")
                if p.is_file() and p.suffix.lower() in _RAW_SUFFIXES
            ]
        return sorted(out)

    def _embed(self, texts: list[str]) -> list[list[float]]:
        assert self.embeddings is not None
        out: list[list[float]] = []
        size = BATCH
        while len(out) < len(texts):
            batch = texts[len(out) : len(out) + size]
            try:
                vecs = self.embeddings.embed_documents(batch)
            except Exception as e:
                # some servers take fewer texts at once: ask for less
                refused = getattr(e, "status_code", None) in (400, 413, 422)
                if not refused or len(batch) <= MIN_BATCH:
                    raise
                size = max(MIN_BATCH, len(batch) // 2)
                continue
            if len(vecs) != len(batch):
                raise ValueError("embedding count mismatch")
            out.extend(vecs)
        return out

    def _probe_dim(self) -> int:
        assert self.embeddings is not None
        try:
            return len(self.embeddings.embed_query("dimension probe"))
        except Exception as e:
            raise _EmbeddingError(str(e)) from e

    @contextlib.contextmanager
    def _only_sync(self, wait_s: float | None) -> Iterator[bool]:
        """One sync of an index at a time, over threads and processes: two at
        once would both send every page to the model. Yields False when another
        is still running after ``wait_s`` seconds (None: wait for it)."""
        try:
            path = self.vault.root / ".index" / "sync.lock"
            fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        except OSError:
            yield True  # no index folder to write in: the sync says why
            return
        try:
            deadline = None if wait_s is None else time.monotonic() + wait_s
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if deadline is not None and time.monotonic() > deadline:
                        yield False
                        return
                    time.sleep(0.1)
            yield True
        finally:
            os.close(fd)  # releases the lock

    def sync(self, full: bool = False, wait_s: float | None = None) -> SyncReport:
        """Bring the index in line with the vault. When another sync runs for
        longer than ``wait_s``, leave it to that one and the next."""
        with self._only_sync(wait_s) as mine:
            return self._sync_now(full) if mine else SyncReport()

    def _sync_now(self, full: bool) -> SyncReport:
        report = SyncReport()
        if self.embeddings is None or self.model_id is None:
            why = self.config_error or "no embedding model configured"
            report.error = f"embedding disabled: {why}"
            return report
        try:
            return self._sync(full, report)
        except _EmbeddingError as e:
            report.error = f"embedding failed: {_one_line(e.__cause__ or e)}"
        except Exception as e:  # noqa: BLE001  # store or filesystem trouble: report, never crash
            report.error = f"index unavailable: {_one_line(e)}"
        return report

    def _sync(self, full: bool, report: SyncReport) -> SyncReport:
        meta = self.store.meta()
        same_model = not full and meta.get("model_id") == self.model_id
        rebuild = not same_model or meta.get("schema") != SCHEMA_VERSION
        # A new schema alone keeps the vectors: they depend only on the text
        # and the model, so a rebuild for it embeds nothing again.
        stored: dict[str, dict[str, bytes]] = self.store.stored() if same_model else {}

        docs: dict[str, list[Chunk]] = {}
        for rel in self._files():
            content = (self.vault.root / rel).read_text(
                encoding="utf-8", errors="replace"
            )
            docs[rel] = chunk_document(rel, content, self.chunk_chars)

        known = {h: blob for hs in stored.values() for h, blob in hs.items()}
        sigs = {} if rebuild else self.store.signatures()
        changed = [
            rel
            for rel, chunks in docs.items()
            if {_signature(c) for c in chunks} != sigs.get(rel, set())
        ]
        if rebuild:
            changed = list(docs)

        def embed_new(known_hashes: set[str]) -> dict[str, list[float]]:
            todo: dict[str, str] = {}
            for rel in changed:
                for c in docs[rel]:
                    if c.hash not in known_hashes:
                        todo.setdefault(c.hash, c.text)
            if not todo:
                return {}
            try:
                vecs = self._embed(list(todo.values()))
                if len(vecs) != len(todo):
                    raise ValueError("embedding count mismatch")
            except Exception as e:
                raise _EmbeddingError(str(e)) from e
            return dict(zip(todo, vecs, strict=True))

        new = embed_new(set(known))
        stored_dim = int(meta.get("dim") or 0)
        if not rebuild and new and len(next(iter(new.values()))) != stored_dim:
            rebuild, stored, known = True, {}, {}
            changed = list(docs)
            new = embed_new(set())
        if rebuild:
            if new:
                dim = len(next(iter(new.values())))
            elif known and int(meta.get("dim") or 0):
                dim = int(meta["dim"])
            else:
                dim = self._probe_dim()
            self.store.reset(self.model_id or "", dim)
            report.rebuilt = True

        report.chunks_embedded = len(new)
        for rel in changed:
            chunks = docs[rel]
            vecs = [
                new[c.hash] if c.hash in new else unpack(known[c.hash]) for c in chunks
            ]
            self.store.replace_path(rel, chunks, vecs)
            report.files_indexed += 1
        gone = [p for p in stored if p not in docs]
        if gone:
            self.store.delete_paths(gone)
            report.files_removed = len(gone)
        return report

    # ---- search ---------------------------------------------------------

    def _fallback(
        self,
        reason: str,
        query: str,
        limit: int,
        type: str | None,
        initiative: str | None,
        platform: str | None,
        person: str | None,
        since: str | None,
        layer: str | None,
        community: str | None = None,
        until: str | None = None,
        recent: bool = False,
    ) -> SearchResult:
        hits: list[PageHit] = []
        if layer != "raw":
            found = keyword_search(
                self.vault,
                query,
                50,
                type,
                initiative,
                platform,
                person,
                since,
                community=community,
            )
            filtered = any((type, initiative, platform, person, since, community))
            hits = rerank(
                self.vault,
                found,
                limit,
                cfg=self.rank,
                until=until,
                recent=recent,
                expand=not filtered,
            )
        return SearchResult(hits, "keyword", f"{reason}; keyword search used")

    def search(
        self,
        query: str,
        limit: int = 10,
        type: str | None = None,
        initiative: str | None = None,
        platform: str | None = None,
        person: str | None = None,
        since: str | None = None,
        layer: str | None = None,
        community: str | None = None,
        until: str | None = None,
        recent: bool = False,
    ) -> SearchResult:
        """Pages for ``query``, best first, ranked again by the graph and by
        time (``core/search/rerank.py``); ``until`` keeps pages dated on or
        before a day, ``recent`` favours the newest."""
        limit = max(1, min(50, int(limit)))

        def fb(reason: str) -> SearchResult:
            return self._fallback(
                reason,
                query,
                limit,
                type,
                initiative,
                platform,
                person,
                since,
                layer,
                community,
                until,
                recent,
            )

        if self.embeddings is None:
            return fb(self.config_error or "no embedding model configured")
        try:
            if self.store.count() == 0:
                return fb("index is empty (run fathom reindex)")
            if self.store.meta().get("model_id") != self.model_id:
                return fb("index was built with another model (run fathom reindex)")
            if self.store.meta().get("schema") != SCHEMA_VERSION:
                return fb("index uses an old schema (run fathom reindex)")
        except Exception as e:  # noqa: BLE001
            return fb(f"index unavailable: {_one_line(e)}")
        try:
            qv = self.embeddings.embed_query(query)
        except Exception as e:  # noqa: BLE001
            return fb(f"embedding failed: {_one_line(e)}")
        filtered = any((type, initiative, platform, person, since, layer, community))
        k = 200 if filtered else min(200, limit * 10)
        try:
            near = self.store.nearest(qv, k)
            kw = self.store.keyword(query, k)
        except Exception as e:  # noqa: BLE001
            return fb(f"index unavailable: {_one_line(e)}")

        fused: dict[str, float] = {}
        chunks: dict[str, Chunk] = {}
        for ranked in (near, kw):
            for rank, hit in enumerate(ranked, start=1):
                key = hit.chunk.key
                chunks[key] = hit.chunk
                fused[key] = fused.get(key, 0.0) + 1.0 / (RRF_K + rank)

        want_type = fold(type) if type else None
        want_initiative = name_keys(self.vault, "initiatives", initiative)
        want_platform = name_keys(self.vault, "platforms", platform)
        want_community = name_keys(self.vault, "communities", community)
        want_person = fold(person).strip() if person else None
        want_since = str(since)[:10] if since else None
        best: dict[str, tuple[float, Chunk]] = {}
        for key, score in fused.items():
            c = chunks[key]
            if layer and c.layer != fold(layer):
                continue
            if want_type and fold(c.type) != want_type:
                continue
            if want_initiative and not want_initiative & {
                fold(p) for p in c.initiatives
            }:
                continue
            if want_platform and not want_platform & {fold(p) for p in c.platforms}:
                continue
            if want_community and not want_community & {fold(p) for p in c.communities}:
                continue
            if want_person and not any(want_person in fold(p) for p in c.people):
                continue
            if want_since and (not c.date or c.date[:10] < want_since):
                continue
            if c.path not in best or score > best[c.path][0]:
                best[c.path] = (score, c)
        ranked_pages = sorted(best.values(), key=lambda t: (-t[0], t[1].path))
        found = [self._page_hit(c, s) for s, c in ranked_pages[:50]]
        if layer != "raw":
            found = rerank(
                self.vault,
                found,
                limit,
                cfg=self.rank,
                until=until,
                recent=recent,
                expand=not filtered,
            )
        return SearchResult(found[:limit], "hybrid")

    @staticmethod
    def _page_hit(chunk: Chunk, score: float) -> PageHit:
        return PageHit(
            path=chunk.path,
            stem=PurePosixPath(chunk.path).stem,
            type=chunk.type,
            title=chunk.title,
            snippet=_snippet(chunk),
            score=score,
        )

    # ---- related pages --------------------------------------------------

    def _resolve(self, path: str) -> str | None:
        paths = list(self.store.stored())
        if path in paths:
            return path
        want = fold(PurePosixPath(path).stem if path.endswith(".md") else path)
        for p in sorted(paths):
            if fold(PurePosixPath(p).stem) == want:
                return p
        return None

    def related(self, path: str, limit: int = 5) -> SearchResult:
        limit = max(1, min(50, int(limit)))
        try:
            resolved = self._resolve(path)
            if resolved is None:
                return SearchResult([], "keyword", f"{path} is not in the index")
            vectors = self.store.page_vectors(resolved)
            if not vectors:
                return SearchResult([], "keyword", f"no vectors for {resolved}")
            near = self.store.nearest(
                _mean(vectors), min(200, limit * 10), exclude_path=resolved
            )
        except Exception as e:  # noqa: BLE001
            return SearchResult([], "keyword", f"index unavailable: {_one_line(e)}")
        best: dict[str, Hit] = {}
        for h in near:
            if h.chunk.path not in best or h.score > best[h.chunk.path].score:
                best[h.chunk.path] = h
        top = sorted(best.values(), key=lambda h: (-h.score, h.chunk.path))[:limit]
        return SearchResult([self._page_hit(h.chunk, h.score) for h in top], "hybrid")

    def near_duplicates(
        self, type: str, threshold: float = 0.92
    ) -> list[tuple[str, str, float]]:
        want = fold(type)
        means: dict[str, list[float]] = {}
        try:
            paths = sorted(self.store.stored())
            for p in paths:
                file = self.vault.root / p
                if not file.is_file():
                    continue
                fm, _ = split_page(file.read_text(encoding="utf-8", errors="replace"))
                if fold(str(fm.get("type") or "")) != want:
                    continue
                vecs = self.store.page_vectors(p)
                if vecs:
                    means[p] = _mean(vecs)
        except Exception:  # noqa: BLE001
            return []
        out: list[tuple[str, str, float]] = []
        items = sorted(means.items())
        for i, (pa, va) in enumerate(items):
            for pb, vb in items[i + 1 :]:
                sim = _cosine(va, vb)
                if sim >= threshold:
                    a, b = sorted((Path(pa).stem, Path(pb).stem))
                    out.append((a, b, sim))
        out.sort(key=lambda t: (-t[2], t[0], t[1]))
        return out


class _EmbeddingError(Exception):
    pass


class _BrokenStore:
    """Stand-in when the store cannot be opened: every operation reports why."""

    def __init__(self, error: BaseException) -> None:
        self._error = error

    def __getattr__(self, name: str):
        def fail(*args, **kwargs):
            raise RuntimeError(_one_line(self._error))

        return fail


def _config_error(e: Exception) -> str:
    return str(e.args[0]) if isinstance(e, KeyError) and e.args else str(e)


def open_indexer(cfg: FathomConfig, vault: Vault, secrets: Secrets) -> Indexer:
    from fathom.core.search.store import SqliteVecStore

    embeddings: Embeddings | None = None
    model_id: str | None = None
    config_error: str | None = None
    try:
        pair = embeddings_for(cfg, secrets)
        if pair is None:
            config_error = "no embedding model configured"
        else:
            embeddings, model_id = pair
    except Exception as e:  # noqa: BLE001
        config_error = _config_error(e)
    store: VectorStore
    try:
        store = SqliteVecStore(vault.root / ".index" / "index.sqlite")
    except Exception as e:  # noqa: BLE001 - the index must never break a session
        store = _BrokenStore(e)  # pyright: ignore[reportAssignmentType] (stand-in store that only raises)
    return Indexer(
        vault,
        store,
        embeddings,
        model_id,
        cfg.search.chunk_chars,
        config_error,
        rank_cfg(cfg),
    )


@dataclass
class IndexStatus:
    """``off`` (words only), ``problem`` (the model cannot be used), ``empty``,
    ``outdated`` (built with another model or by an older version) or ``ready``."""

    state: Literal["off", "problem", "empty", "outdated", "ready"]
    pages: int = 0
    note: str = ""


def index_status(cfg: FathomConfig, vault: Vault, secrets: Secrets) -> IndexStatus:
    """Does the index fit the search model? Asks no server and changes nothing."""
    if cfg.search.embedding_profile is None:
        return IndexStatus("off")
    if not (vault.root / ".index" / "index.sqlite").is_file():
        try:
            embeddings_for(cfg, secrets)
        except Exception as e:  # noqa: BLE001
            return IndexStatus("problem", note=_config_error(e))
        return IndexStatus("empty")
    indexer = open_indexer(cfg, vault, secrets)
    try:
        if indexer.embeddings is None:
            return IndexStatus("problem", note=indexer.config_error or "")
        meta = indexer.store.meta()
        if not meta:
            return IndexStatus("empty")
        if (meta.get("model_id"), meta.get("schema")) != (
            indexer.model_id,
            SCHEMA_VERSION,
        ):
            return IndexStatus("outdated")
        pages = len(indexer.store.signatures())
    except Exception as e:  # noqa: BLE001
        return IndexStatus("problem", note=_one_line(e))
    finally:
        indexer.close()
    return IndexStatus("ready" if pages else "empty", pages)


__all__ = [
    "IndexStatus",
    "Indexer",
    "SearchResult",
    "SyncReport",
    "index_status",
    "open_indexer",
]
