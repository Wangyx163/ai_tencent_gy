"""Append-only run_log with content-key sanitization and ContextVar span tracking."""

from __future__ import annotations

import json
import logging
import math
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any, Callable, Iterator, Mapping
from uuid import uuid4

from .types import RECORD_TYPES, SPAN_KINDS, SPAN_STATUSES

MAX_STRING_CHARS = 200
MAX_LIST_ITEMS = 100
CONTENT_KEY_PARTS = (
    "prompt",
    "messages",
    "content",
    "raw",
    "transcript",
    "text",
    "body",
    "arguments",
)


def _is_content_key(key: str) -> bool:
    lowered = key.lower()
    return any(part in lowered for part in CONTENT_KEY_PARTS)


def sanitize(value: Any) -> tuple[Any, int]:
    """Strip long content keys and cap string length so run_log stays metadata-only."""

    dropped = 0

    def clean(item: Any) -> Any:
        nonlocal dropped
        if item is None or isinstance(item, (bool, int)):
            return item
        if isinstance(item, float):
            return item if math.isfinite(item) else None
        if isinstance(item, str):
            return item[:MAX_STRING_CHARS]
        if isinstance(item, Mapping):
            out: dict[str, Any] = {}
            for key, sub in item.items():
                name = str(key)
                if _is_content_key(name):
                    dropped += 1
                    continue
                out[name[:MAX_STRING_CHARS]] = clean(sub)
            return out
        if isinstance(item, (list, tuple, set, frozenset)):
            return [clean(sub) for sub in list(item)[:MAX_LIST_ITEMS]]
        return str(item)[:MAX_STRING_CHARS]

    return clean(value), dropped


def format_time(moment: datetime | str) -> str:
    if isinstance(moment, str):
        moment = parse_log_time(moment)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    moment = moment.astimezone(UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def parse_log_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def new_trace_id() -> str:
    return uuid4().hex


def new_span_id() -> str:
    return uuid4().hex[:16]


class Span:
    def __init__(
        self,
        *,
        trace_id: str,
        span_id: str,
        parent: "Span | None",
        name: str,
        kind: str,
        attrs: dict[str, Any],
        episode_id: str | None,
    ):
        self.trace_id = trace_id
        self.span_id = span_id
        self.parent = parent
        self.name = name
        self.kind = kind
        self.attrs = attrs
        self.end_attrs: dict[str, Any] = {}
        self.episode_id = episode_id
        self._status: str | None = None

    @property
    def parent_span_id(self) -> str | None:
        return self.parent.span_id if self.parent is not None else None

    @property
    def status(self) -> str | None:
        return self._status

    @status.setter
    def status(self, value: str | None) -> None:
        if value is not None and value not in SPAN_STATUSES:
            raise ValueError(f"unknown span status {value!r}")
        self._status = value

    def set(self, key: str, value: Any) -> None:
        self.end_attrs[key] = value

    def update(self, attrs: Mapping[str, Any]) -> None:
        self.end_attrs.update(attrs)


class NullSpan(Span):
    def __init__(self, name: str = "", kind: str = "code"):
        super().__init__(
            trace_id="",
            span_id="",
            parent=None,
            name=name,
            kind=kind,
            attrs={},
            episode_id=None,
        )


class RunLog:
    """Best-effort append-only telemetry log backed by SQLite."""

    def __init__(
        self,
        db: Any,
        *,
        clock: Callable[[], datetime] | None = None,
        logger: logging.Logger | None = None,
    ):
        self.db = db
        self._clock = clock or (lambda: datetime.now(UTC))
        self._logger = logger or logging.getLogger("zhuowei.runlog")
        self._current: ContextVar[Span | None] = ContextVar(
            f"zhuowei_runlog_span_{id(self)}", default=None
        )
        self._lock = threading.Lock()
        self.write_errors = 0
        self.dropped_fields = 0

    def now(self) -> str:
        return format_time(self._clock())

    def current(self) -> Span | None:
        return self._current.get()

    def record(
        self,
        type: str,
        data: Mapping[str, Any],
        *,
        trace_id: str,
        span_id: str | None = None,
        parent_span_id: str | None = None,
        episode_id: str | None = None,
        time: datetime | str | None = None,
    ) -> bool:
        if type not in RECORD_TYPES:
            raise ValueError(f"unknown run_log type {type!r}")
        clean, dropped = sanitize(dict(data))
        if dropped:
            self.dropped_fields += dropped
            clean["dropped_fields"] = dropped
        stamp = format_time(time) if time is not None else self.now()
        try:
            encoded = json.dumps(clean, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            with self._lock:
                with self.db.transaction() as cursor:
                    cursor.execute(
                        "INSERT INTO run_log(trace_id, span_id, parent_span_id, "
                        "type, time, episode_id, data) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            trace_id,
                            span_id or new_span_id(),
                            parent_span_id,
                            type,
                            stamp,
                            episode_id,
                            encoded,
                        ),
                    )
        except Exception:
            self.write_errors += 1
            self._logger.exception("run_log write failed (%s)", type)
            return False
        return True

    @contextmanager
    def span(
        self,
        name: str,
        kind: str,
        attrs: Mapping[str, Any] | None = None,
        links: list[Mapping[str, Any]] | None = None,
        *,
        episode_id: str | None = None,
        trace_id: str | None = None,
    ) -> Iterator[Span]:
        if kind not in SPAN_KINDS:
            raise ValueError(f"unknown span kind {kind!r}")
        parent = self._current.get()
        if parent is not None and parent.trace_id:
            resolved_trace = parent.trace_id
            resolved_episode = episode_id or parent.episode_id
        else:
            parent = None
            resolved_trace = trace_id or new_trace_id()
            resolved_episode = episode_id
        span = Span(
            trace_id=resolved_trace,
            span_id=new_span_id(),
            parent=parent,
            name=name,
            kind=kind,
            attrs=dict(attrs or {}),
            episode_id=resolved_episode,
        )
        self.record(
            "span/start",
            {
                "name": name,
                "kind": kind,
                "attrs": span.attrs,
                "links": [dict(link) for link in (links or [])],
            },
            trace_id=span.trace_id,
            span_id=span.span_id,
            parent_span_id=span.parent_span_id,
            episode_id=span.episode_id,
        )
        token = self._current.set(span)
        try:
            yield span
        except BaseException as error:
            if span.status is None or span.status == "ok":
                span.status = "error"
            span.end_attrs.setdefault("error.type", type(error).__name__)
            raise
        finally:
            self._current.reset(token)
            self.record(
                "span/end",
                {"status": span.status or "ok", "attrs": span.end_attrs},
                trace_id=span.trace_id,
                span_id=span.span_id,
                parent_span_id=span.parent_span_id,
                episode_id=span.episode_id,
            )
