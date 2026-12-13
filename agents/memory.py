"""Persistent SQLite memory with weighted retrieval and optional embeddings."""

from __future__ import annotations

import json
import math
import re
import sqlite3
import unicodedata
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from threading import RLock
from typing import Iterable


class MemoryKind(str, Enum):
    OBSERVATION = "observation"
    REFLECTION = "reflection"
    PLAN = "plan"


@dataclass(frozen=True)
class MemoryRecord:
    id: int
    agent_id: str
    kind: MemoryKind
    content: str
    tick: int
    day: int
    time: str
    importance: int
    tags: tuple[str, ...] = ()
    embedding: tuple[float, ...] | None = None
    session_id: str = "default"
    created_at: str = ""
    score: float = 0.0


@dataclass(frozen=True)
class MemoryWeights:
    recency: float = 0.3
    importance: float = 0.3
    similarity: float = 0.4

    def __post_init__(self) -> None:
        values = (self.recency, self.importance, self.similarity)
        if any(type(value) not in (int, float) or not math.isfinite(value) or value < 0 for value in values):
            raise ValueError("memory weights must be finite non-negative numbers")
        if sum(values) <= 0:
            raise ValueError("at least one memory weight must be positive")


PERSIAN_STOPWORDS = {"و", "در", "به", "از", "با", "که", "است", "شد", "یک", "این", "آن", "را", "برای"}


def _tokens(text: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", text.casefold()).replace("\u200c", " ")
    normalized = normalized.translate(str.maketrans({"ي": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه", "أ": "ا", "إ": "ا"}))
    normalized = "".join(char for char in normalized if unicodedata.category(char) not in ("Mn", "Cf"))
    return {token for token in re.findall(r"[^\W_]+", normalized, flags=re.UNICODE)
            if len(token) > 1 and token not in PERSIAN_STOPWORDS}


def lexical_similarity(query: str, text: str) -> float:
    query_tokens = _tokens(query)
    text_tokens = _tokens(text)
    if not query_tokens or not text_tokens:
        return 0.0
    return len(query_tokens & text_tokens) / math.sqrt(len(query_tokens) * len(text_tokens))


def cosine_similarity(left: Iterable[float], right: Iterable[float]) -> float:
    left = tuple(left)
    right = tuple(right)
    if not left or len(left) != len(right):
        return 0.0
    numerator = sum(a * b for a, b in zip(left, right))
    denominator = math.sqrt(sum(a * a for a in left) * sum(b * b for b in right))
    if denominator == 0:
        return 0.0
    return max(0.0, min(1.0, numerator / denominator))


class MemoryStore:
    def __init__(self, path: str | Path = ":memory:", *, db_path: str | Path | None = None,
                 recency_half_life_ticks: int = 24) -> None:
        if db_path is not None:
            path = db_path
        if type(recency_half_life_ticks) is not int or recency_half_life_ticks <= 0:
            raise ValueError("recency_half_life_ticks must be a positive integer")
        self.path = str(path)
        if self.path != ":memory:":
            self.path = str(Path(self.path).expanduser())
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.recency_half_life_ticks = recency_half_life_ticks
        self._lock = RLock()
        self._closed = False
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_id TEXT NOT NULL,
                kind TEXT NOT NULL CHECK (kind IN ('observation', 'reflection', 'plan')),
                content TEXT NOT NULL,
                tick INTEGER NOT NULL,
                day INTEGER NOT NULL,
                time TEXT NOT NULL,
                importance INTEGER NOT NULL CHECK (importance BETWEEN 0 AND 10),
                tags TEXT NOT NULL DEFAULT '[]',
                embedding TEXT,
                session_id TEXT NOT NULL DEFAULT 'default',
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS memories_agent_tick ON memories(agent_id, tick DESC, id DESC);
            CREATE INDEX IF NOT EXISTS memories_agent_kind ON memories(agent_id, kind, id DESC);
        """)
        self.connection.commit()

    def _row(self, row: sqlite3.Row) -> MemoryRecord:
        return MemoryRecord(
            id=row["id"], agent_id=row["agent_id"], kind=MemoryKind(row["kind"]),
            content=row["content"], tick=row["tick"], day=row["day"], time=row["time"],
            importance=row["importance"], tags=tuple(json.loads(row["tags"])),
            embedding=tuple(json.loads(row["embedding"])) if row["embedding"] else None,
            session_id=row["session_id"], created_at=row["created_at"],
        )

    def add(self, agent_id: str, kind: MemoryKind | str, content: str, *, tick: int,
            day: int = 1, time: str = "08:00", importance: int = 3,
            tags: Iterable[str] = (), embedding: Iterable[float] | None = None,
            session_id: str = "default", created_at: str | None = None) -> MemoryRecord:
        if not isinstance(agent_id, str) or not agent_id.strip():
            raise ValueError("agent_id must be non-empty")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("memory content must be non-empty")
        if type(tick) is not int or tick < 0 or type(day) is not int or day < 1:
            raise ValueError("tick must be non-negative and day must be positive")
        if type(importance) is not int or not 0 <= importance <= 10:
            raise ValueError("importance must be an integer from 0 to 10")
        kind = MemoryKind(kind)
        tags = tuple(str(tag) for tag in tags if str(tag).strip())
        vector = None
        if embedding is not None:
            vector = tuple(float(value) for value in embedding)
            if not vector or any(not math.isfinite(value) for value in vector):
                raise ValueError("embedding must contain finite numbers")
        timestamp = created_at or datetime.now(timezone.utc).isoformat()
        with self._lock:
            cursor = self.connection.execute(
                """INSERT INTO memories
                   (agent_id, kind, content, tick, day, time, importance, tags, embedding, session_id, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (agent_id, kind.value, content.strip()[:2000], tick, day, time, importance,
                 json.dumps(tags, ensure_ascii=False), json.dumps(vector) if vector is not None else None,
                 session_id, timestamp),
            )
            self.connection.commit()
            return self.get(cursor.lastrowid)

    add_memory = add

    def get(self, memory_id: int) -> MemoryRecord | None:
        with self._lock:
            row = self.connection.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
        return self._row(row) if row else None

    def list(self, agent_id: str | None = None, *, kind: MemoryKind | str | None = None,
             limit: int | None = None, session_id: str | None = None) -> list[MemoryRecord]:
        clauses: list[str] = []
        values: list[object] = []
        if agent_id is not None:
            clauses.append("agent_id = ?")
            values.append(agent_id)
        if kind is not None:
            clauses.append("kind = ?")
            values.append(MemoryKind(kind).value)
        if session_id is not None:
            clauses.append("session_id = ?")
            values.append(session_id)
        query = "SELECT * FROM memories"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY tick DESC, id DESC"
        if limit is not None:
            if type(limit) is not int or limit < 0:
                raise ValueError("limit must be non-negative")
            query += " LIMIT ?"
            values.append(limit)
        with self._lock:
            rows = self.connection.execute(query, values).fetchall()
        return [self._row(row) for row in rows]

    def recent(self, agent_id: str, limit: int = 5, *, session_id: str | None = None) -> list[MemoryRecord]:
        return self.list(agent_id, limit=limit, session_id=session_id)

    def plans_for_day(self, agent_id: str, day: int, *, session_id: str | None = None) -> list[MemoryRecord]:
        query = "SELECT * FROM memories WHERE agent_id = ? AND kind = 'plan' AND day = ?"
        values: list[object] = [agent_id, day]
        if session_id is not None:
            query += " AND session_id = ?"
            values.append(session_id)
        query += " ORDER BY id DESC"
        with self._lock:
            rows = self.connection.execute(query, values).fetchall()
        return [self._row(row) for row in rows]

    def retrieve(self, agent_id: str, query: str = "", *, current_tick: int | None = None,
                 limit: int = 5, top_k: int | None = None, weights: MemoryWeights | None = None,
                 query_embedding: Iterable[float] | None = None,
                 kind: MemoryKind | str | None = None, session_id: str | None = None) -> list[MemoryRecord]:
        if top_k is not None:
            limit = top_k
        if type(limit) is not int or limit < 0:
            raise ValueError("limit must be non-negative")
        if limit == 0:
            return []
        weights = weights or MemoryWeights()
        records = self.list(agent_id, kind=kind, session_id=session_id)
        if not records:
            return []
        if current_tick is None:
            current_tick = max(record.tick for record in records)
        vector = tuple(query_embedding) if query_embedding is not None else None
        total_weight = weights.recency + weights.importance + weights.similarity
        scored: list[MemoryRecord] = []
        for record in records:
            age = max(0, current_tick - record.tick)
            recency = 0.5 ** (age / self.recency_half_life_ticks)
            importance = record.importance / 10
            text = record.content + " " + " ".join(record.tags)
            similarity = lexical_similarity(query, text)
            if vector is not None and record.embedding is not None:
                similarity = max(similarity, cosine_similarity(vector, record.embedding))
            score = (weights.recency * recency + weights.importance * importance
                     + weights.similarity * similarity) / total_weight
            scored.append(replace(record, score=score))
        scored.sort(key=lambda record: (-record.score, -record.tick, -record.id))
        return scored[:limit]

    search = retrieve

    def set_embedding(self, memory_id: int, embedding: Iterable[float]) -> None:
        vector = tuple(float(value) for value in embedding)
        if not vector or any(not math.isfinite(value) for value in vector):
            raise ValueError("embedding must contain finite numbers")
        with self._lock:
            self.connection.execute("UPDATE memories SET embedding = ? WHERE id = ?",
                                    (json.dumps(vector), memory_id))
            self.connection.commit()

    def clear(self, agent_id: str | None = None) -> None:
        with self._lock:
            if agent_id is None:
                self.connection.execute("DELETE FROM memories")
            else:
                self.connection.execute("DELETE FROM memories WHERE agent_id = ?", (agent_id,))
            self.connection.commit()

    def close(self) -> None:
        if not self._closed:
            self.connection.close()
            self._closed = True

    def __enter__(self) -> MemoryStore:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
