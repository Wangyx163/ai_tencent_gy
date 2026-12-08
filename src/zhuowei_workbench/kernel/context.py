"""Scoped plugin context."""

from __future__ import annotations

import logging
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Any, Mapping

from .types import Listener, MissingDependency, ServiceNotInjected, Veto

if TYPE_CHECKING:
    from .registry import Kernel
    from .runlog import Span


class Context:
    def __init__(self, kernel: "Kernel", plugin_name: str, inject: tuple[str, ...]):
        self._kernel = kernel
        self.name = plugin_name
        self.inject = tuple(inject)
        self.logger = logging.getLogger(f"zhuowei.{plugin_name}")

    def get(self, name: str) -> Any:
        if name not in self.inject:
            raise ServiceNotInjected(f"{self.name} did not inject {name!r}")
        return self._kernel.service(name)

    def on(self, hook: str, listener: Listener, *, prepend: bool = False) -> None:
        self._kernel.on(hook, listener, prepend=prepend, owner=self.name)

    def emit(self, hook: str, payload: Mapping[str, Any]) -> None:
        self._kernel.emit(hook, payload)

    def bail(self, hook: str, payload: Mapping[str, Any]) -> Veto | None:
        return self._kernel.bail(hook, payload)

    def record(self, type: str, data: Mapping[str, Any], **where: Any) -> bool:
        runlog = self._kernel.runlog
        if runlog is None:
            raise MissingDependency(self.name, ("runlog",))
        return runlog.record(type, data, **where)

    def span(
        self,
        name: str,
        kind: str,
        attrs: Mapping[str, Any] | None = None,
        links: list[Mapping[str, Any]] | None = None,
        **where: Any,
    ) -> AbstractContextManager["Span"]:
        return self._kernel.span(name, kind, attrs, links, **where)
