"""Types only: shapes shared between kernel, plugins, and services."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Literal, Mapping, Protocol

SpanKind = Literal["run", "step", "model", "code", "outbox", "human"]
SpanStatus = Literal["ok", "degraded", "error", "timeout", "rejected"]
RecordType = Literal["span/start", "span/end", "hook/veto", "internal/plugin"]

SPAN_KINDS: frozenset[str] = frozenset({"run", "step", "model", "code", "outbox", "human"})
SPAN_STATUSES: frozenset[str] = frozenset({"ok", "degraded", "error", "timeout", "rejected"})
RECORD_TYPES: frozenset[str] = frozenset({"span/start", "span/end", "hook/veto", "internal/plugin"})

Listener = Callable[[Mapping[str, Any]], Any]


@dataclass(frozen=True)
class Veto:
    """A guard's refusal returned from a `bail` listener."""

    reason_code: str
    reason: str = ""


class KernelError(Exception):
    """Base for kernel errors."""


class ConfigError(KernelError, ValueError):
    """Plugin config validation failed."""


class MissingDependency(KernelError, LookupError):
    """A plugin requested a service not yet provided."""


class ServiceNotInjected(KernelError, LookupError):
    """A plugin tried to access a service not listed in its `inject` tuple."""


class PluginDefinitionError(KernelError, TypeError):
    """Invalid plugin object or duplicate registration."""


class ModelCallVetoed(KernelError, RuntimeError):
    """A `model/before-request` guard refused the call."""

    def __init__(self, veto: Veto):
        super().__init__(f"model call vetoed: {veto.reason_code} {veto.reason}".strip())
        self.veto = veto
        self.error_code = veto.reason_code


class FunctionPlugin(Protocol):
    name: str
    inject: tuple[str, ...]
    Config: Any

    def apply(self, ctx: Any, config: Any) -> None: ...
