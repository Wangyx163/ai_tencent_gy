"""Kernel: register services/plugins, dispatch hooks, own runlog spans."""

from __future__ import annotations

import logging
import re
from contextlib import contextmanager
from typing import Any, ClassVar, Iterator, Mapping

from . import hooks as H
from .context import Context
from .runlog import NullSpan, RunLog, Span, new_span_id, new_trace_id
from .types import ConfigError, Listener, MissingDependency, PluginDefinitionError, Veto

PLUGIN_NAME = re.compile(r"^[a-z][a-z0-9]*\.[a-z][a-z0-9_-]*$")
_START_HOOKS = {"run": H.RUN_START, "step": H.STEP_START}
_END_HOOKS = {"run": H.RUN_END, "step": H.STEP_END}


class Service:
    provide: ClassVar[str] = ""
    inject: ClassVar[tuple[str, ...]] = ()
    Config: ClassVar[Any] = None

    def __init__(self, ctx: Context, config: Any):
        self.ctx = ctx
        self.config = config


def _build_config(plugin_name: str, config_type: Any, config: Any) -> Any:
    if config_type is None:
        if config is not None:
            raise ConfigError(f"{plugin_name} takes no config")
        return None
    if isinstance(config_type, type) and isinstance(config, config_type):
        built = config
    else:
        if config is None:
            config = {}
        if not isinstance(config, Mapping):
            raise ConfigError(f"{plugin_name} config must be a mapping")
        try:
            built = config_type(**config)
        except (TypeError, ValueError) as error:
            raise ConfigError(f"{plugin_name} config is invalid: {error}") from error
    return built


class Kernel:
    def __init__(self, *, logger: logging.Logger | None = None):
        self.logger = logger or logging.getLogger("zhuowei.kernel")
        self._services: dict[str, Any] = {}
        self._plugins: dict[str, dict[str, Any]] = {}
        self._hooks = H.Hooks(logger=self.logger, on_veto=self._record_veto)
        self.boot_trace_id = new_trace_id()

    def provide(self, name: str, service: Any) -> None:
        if not name or not isinstance(name, str):
            raise ValueError("a provided service needs a name")
        if name in self._services:
            raise ValueError(f"{name!r} is already provided")
        self._services[name] = service

    def service(self, name: str) -> Any:
        return self._services[name]

    @property
    def runlog(self) -> RunLog | None:
        found = self._services.get("runlog")
        return found if isinstance(found, RunLog) else None

    @property
    def plugins(self) -> tuple[str, ...]:
        return tuple(self._plugins)

    def use(self, plugin: Any, config: Any = None) -> None:
        if isinstance(plugin, type) and issubclass(plugin, Service):
            kind = "service"
            name = getattr(plugin, "name", "") or plugin.provide
            if not plugin.provide:
                raise PluginDefinitionError(f"{plugin.__name__} declares no provide")
        else:
            kind = "function"
            for attr in ("name", "inject", "Config", "apply"):
                if not hasattr(plugin, attr):
                    raise PluginDefinitionError(f"{plugin!r} is missing {attr!r}")
            name = plugin.name
        if not isinstance(name, str) or not PLUGIN_NAME.match(name):
            raise PluginDefinitionError(f"plugin name {name!r} must look like 'type.name'")
        if name in self._plugins:
            raise PluginDefinitionError(f"{name} is already registered")
        inject = tuple(plugin.inject or ())
        built = _build_config(name, plugin.Config, config)
        missing = tuple(dep for dep in inject if dep not in self._services)
        if missing:
            raise MissingDependency(name, missing)
        ctx = Context(self, name, inject)
        if kind == "service":
            self.provide(plugin.provide, plugin(ctx, built))
        else:
            plugin.apply(ctx, built)
        self._plugins[name] = {"kind": kind, "inject": inject}
        self.emit(H.INTERNAL_PLUGIN, {"name": name, "kind": kind, "inject": list(inject)})
        if self.runlog is not None:
            self.runlog.record(
                "internal/plugin",
                {"name": name, "kind": kind, "inject": list(inject)},
                trace_id=self.boot_trace_id,
            )

    def on(
        self, hook: str, listener: Listener, *, prepend: bool = False, owner: str = ""
    ) -> None:
        self._hooks.on(hook, listener, prepend=prepend, owner=owner)

    def emit(self, hook: str, payload: Mapping[str, Any]) -> None:
        self._hooks.emit(hook, payload)

    def bail(self, hook: str, payload: Mapping[str, Any]) -> Veto | None:
        return self._hooks.bail(hook, payload)

    def _record_veto(self, hook: str, veto: Veto, payload: Mapping[str, Any]) -> None:
        runlog = self.runlog
        if runlog is None:
            return
        current = runlog.current()
        runlog.record(
            "hook/veto",
            {"hook": hook, "reason_code": veto.reason_code, "reason": veto.reason},
            trace_id=current.trace_id if current else new_trace_id(),
            span_id=current.span_id if current else new_span_id(),
            parent_span_id=current.parent_span_id if current else None,
            episode_id=current.episode_id if current else None,
        )

    @contextmanager
    def span(
        self,
        name: str,
        kind: str,
        attrs: Mapping[str, Any] | None = None,
        links: list[Mapping[str, Any]] | None = None,
        **where: Any,
    ) -> Iterator[Span]:
        runlog = self.runlog
        if runlog is None:
            yield NullSpan(name, kind)
            return
        with runlog.span(name, kind, attrs, links, **where) as span:
            start = _START_HOOKS.get(kind)
            if start:
                self.emit(start, {"span": span})
            try:
                yield span
            finally:
                end = _END_HOOKS.get(kind)
                if end:
                    self.emit(end, {"span": span})
