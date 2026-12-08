"""Hook names and `on`/`emit`/`bail` dispatcher."""

from __future__ import annotations

import logging
from typing import Any, Callable, Mapping

from .types import Listener, Veto

RUN_START = "run/start"
RUN_END = "run/end"
STEP_START = "step/start"
STEP_END = "step/end"
MODEL_BEFORE_REQUEST = "model/before-request"
MODEL_AFTER_RESPONSE = "model/after-response"
OUTBOX_BEFORE_SEND = "outbox/before-send"
OUTBOX_AFTER_SEND = "outbox/after-send"
# P2 reserved extension hook for face blur / privacy transformation
ASSET_PRIVACY_TRANSFORM = "asset/privacy-transform"
INTERNAL_PLUGIN = "internal/plugin"

ALL_HOOKS: tuple[str, ...] = (
    RUN_START,
    RUN_END,
    STEP_START,
    STEP_END,
    MODEL_BEFORE_REQUEST,
    MODEL_AFTER_RESPONSE,
    OUTBOX_BEFORE_SEND,
    OUTBOX_AFTER_SEND,
    ASSET_PRIVACY_TRANSFORM,
    INTERNAL_PLUGIN,
)

BAIL_HOOKS: frozenset[str] = frozenset({MODEL_BEFORE_REQUEST, OUTBOX_BEFORE_SEND})
GUARD_ERROR = "GUARD_ERROR"


def _require_known(hook: str) -> None:
    if hook not in ALL_HOOKS:
        raise ValueError(f"unknown hook {hook!r}; declare it in kernel/hooks.py")


class Hooks:
    """Listener table plus per-hook error counters."""

    def __init__(
        self,
        *,
        logger: logging.Logger,
        on_veto: Callable[[str, Veto, Mapping[str, Any]], None] | None = None,
    ):
        self._listeners: dict[str, list[tuple[str, Listener]]] = {}
        self._logger = logger
        self._on_veto = on_veto
        self.errors: dict[str, int] = {}

    def on(
        self, hook: str, listener: Listener, *, prepend: bool = False, owner: str = ""
    ) -> None:
        _require_known(hook)
        entries = self._listeners.setdefault(hook, [])
        if prepend:
            entries.insert(0, (owner, listener))
        else:
            entries.append((owner, listener))

    def listeners(self, hook: str) -> list[Listener]:
        return [listener for _, listener in self._listeners.get(hook, [])]

    def emit(self, hook: str, payload: Mapping[str, Any]) -> None:
        _require_known(hook)
        for owner, listener in list(self._listeners.get(hook, [])):
            try:
                listener(payload)
            except Exception:
                self.errors[hook] = self.errors.get(hook, 0) + 1
                self._logger.exception("listener %s on %s raised; continuing", owner or listener, hook)

    def bail(self, hook: str, payload: Mapping[str, Any]) -> Veto | None:
        _require_known(hook)
        for owner, listener in list(self._listeners.get(hook, [])):
            try:
                answer = listener(payload)
            except Exception as error:
                self.errors[hook] = self.errors.get(hook, 0) + 1
                self._logger.exception("guard %s on %s raised", owner or listener, hook)
                answer = Veto(GUARD_ERROR, f"{type(error).__name__} in {owner or 'guard'}")
            if answer is None:
                continue
            veto = answer if isinstance(answer, Veto) else Veto(str(answer))
            if self._on_veto is not None:
                self._on_veto(hook, veto, payload)
            return veto
        return None
