import os
import socket
from pathlib import Path
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from src.config import Settings

router = APIRouter()
settings = Settings()


@router.get("/healthz")
async def healthz():
    return {"status": "ok"}


@router.get("/readyz")
async def readyz():
    import httpx
    checks = {}

    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            # inventory-api serves its health check at /healthz (app/inventory-api/internal/handler/handler.go)
            resp = await client.get(f"{settings.inventory_api_url}/healthz")
            checks["inventory_api"] = resp.status_code == 200
    except Exception:
        checks["inventory_api"] = False

    all_ready = all(checks.values())
    body = {
        "status": "ready" if all_ready else "not ready",
        "checks": checks,
    }
    # A readiness probe reads the HTTP status, not the body: say "not ready" with 503.
    return JSONResponse(body, status_code=200 if all_ready else 503)


@router.get("/api/v1/info")
async def info():
    return {
        "service": "orders-api",
        "version": settings.app_version,
        "hostname": socket.gethostname(),
        "container": Path("/.dockerenv").exists(),
        "kubernetes": os.environ.get("KUBERNETES_SERVICE_HOST", "") != "",
        "namespace": os.environ.get("POD_NAMESPACE", ""),
        "pod": os.environ.get("POD_NAME", ""),
    }
