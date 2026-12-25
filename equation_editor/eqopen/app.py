"""One-call wiring for the local open API and the single-instance listener.

A desktop or server entry point calls :func:`start_app_services` once. It
builds the broker with the per-user signing key and settings, attaches the
``/api/open/*`` routes to the request handler class, and becomes the primary
instance (or reports that another instance already owns the endpoint so the
caller can forward and exit).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

from .broker import OpenBroker
from .instance import AlreadyRunning, InstanceServer
from .server_api import OpenApi, install, start_instance_server


@dataclass
class AppServices:
    broker: OpenBroker
    api: OpenApi
    instance: Optional[InstanceServer]
    already_running: bool

    def stop(self) -> None:
        if self.instance is not None:
            self.instance.stop()
            self.instance = None


def start_app_services(handler_cls: Optional[type] = None, *,
                       focus: Optional[Callable[[Dict[str, Any]], Any]] = None,
                       on_open: Optional[Callable[[Dict[str, Any]], Any]] = None,
                       on_shutdown: Optional[Callable[[], Any]] = None,
                       start_ipc: bool = True,
                       broker: Optional[OpenBroker] = None) -> AppServices:
    """Attach the open routes and become the primary single-instance server.

    When another Formularly process already holds the single-instance lock,
    ``already_running`` is True, ``instance`` is None, and the caller should
    forward its argument to that process (``eqopen open <url>`` does this) or
    simply focus it and exit.
    """
    broker = broker or OpenBroker()
    api = OpenApi(broker=broker, settings_store=broker.settings_store, on_open=on_open)
    if handler_cls is not None:
        install(handler_cls, api)
    instance: Optional[InstanceServer] = None
    already_running = False
    if start_ipc:
        try:
            instance = start_instance_server(broker, focus=focus, on_shutdown=on_shutdown)
        except AlreadyRunning:
            already_running = True
    return AppServices(broker=broker, api=api, instance=instance, already_running=already_running)
