from __future__ import annotations

import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.errors import register_error_handlers
from api.routers import (
    analyze,
    auth,
    campaigns,
    detection_health,
    eval as eval_router,
    health,
    incidents,
    ingest,
    live_demo,
    mitigation,
    mock_remediation,
    rules,
    suppressions,
    users,
    verification,
)
from api.settings import settings

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    # Build the live demo's baseline cache in the background at startup, so
    # the first click on the attack console is as fast as every later one.
    # Best-effort: a failure here only means the first click pays for it.
    def _warm() -> None:
        try:
            from api.live_demo import warm_up
            warm_up()
        except Exception as exc:  # noqa: BLE001
            print(f"live demo warm-up skipped: {exc}", flush=True)
    threading.Thread(target=_warm, daemon=True).start()
    yield


app = FastAPI(title="SentinelTrace API", version="1.0.0", openapi_url="/api/v1/openapi.json",
              docs_url="/docs", lifespan=_lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

register_error_handlers(app)

api_v1 = "/api/v1"
app.include_router(health.router, prefix=api_v1)
app.include_router(auth.router, prefix=api_v1)
app.include_router(suppressions.router, prefix=api_v1)
app.include_router(users.router, prefix=api_v1)
app.include_router(incidents.router, prefix=api_v1)
app.include_router(campaigns.router, prefix=api_v1)
app.include_router(rules.router, prefix=api_v1)
app.include_router(detection_health.router, prefix=api_v1)
app.include_router(eval_router.router, prefix=api_v1)
app.include_router(analyze.router, prefix=api_v1)
app.include_router(ingest.router, prefix=api_v1)
app.include_router(live_demo.router, prefix=api_v1)
app.include_router(mitigation.router, prefix=api_v1)
app.include_router(mock_remediation.router, prefix=api_v1)
app.include_router(verification.router, prefix=api_v1)
