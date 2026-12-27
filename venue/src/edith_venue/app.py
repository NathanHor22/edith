"""Application factory.

Later batches (Q&A sessions, cloud sync, upload leases) add routers via `extra_routers` and reuse
`edith_venue.deps` for DB access and event-scoped auth. Migrations are appended in `db.MIGRATIONS`.
"""

from __future__ import annotations

import time
from typing import Callable, Iterable

from fastapi import APIRouter, FastAPI

from . import db
from .config import Settings
from .context import AppContext
from .delivery import CloudSink, DeliveryTransport, HttpCloudSink, TestInboxTransport
from .errors import ApiError, api_error_handler
from .routers import CORE_ROUTERS
from .security import PackageSigner


def create_app(
    settings: Settings | None = None,
    *,
    clock: Callable[[], float] = time.time,
    transport: DeliveryTransport | None = None,
    cloud_sink: CloudSink | None = None,
    extra_routers: Iterable[APIRouter] = (),
) -> FastAPI:
    settings = settings or Settings.from_env()
    conn = db.connect(settings.database_path)
    try:
        db.migrate(conn)
    finally:
        conn.close()

    if cloud_sink is None and settings.cloud_export_url:
        cloud_sink = HttpCloudSink(settings.cloud_export_url, settings.cloud_export_token)
    ctx = AppContext(
        settings=settings,
        clock=clock,
        signer=PackageSigner(settings.master_secret),
        transport=transport or TestInboxTransport(lambda: db.connect(settings.database_path), clock),
        cloud_sink=cloud_sink,
    )

    app = FastAPI(title="Edith venue service", version="0.1.0")
    app.state.ctx = ctx
    app.add_exception_handler(ApiError, api_error_handler)  # type: ignore[arg-type]
    for router in (*CORE_ROUTERS, *extra_routers):
        app.include_router(router)
    return app
