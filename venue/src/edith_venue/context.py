from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from . import db
from .config import Settings
from .security import PackageSigner

if TYPE_CHECKING:
    from .delivery import CloudSink, DeliveryTransport


@dataclass
class AppContext:
    """Everything a request handler needs. Stored on app.state.ctx; routers read it via deps."""

    settings: Settings
    clock: Callable[[], float]
    signer: PackageSigner
    transport: "DeliveryTransport"
    cloud_sink: "CloudSink | None"

    def connect(self) -> sqlite3.Connection:
        return db.connect(self.settings.database_path)

    def now(self) -> float:
        return float(self.clock())
