import os
import socket
from pathlib import Path
from fastapi import APIRouter
from src.config import Settings

router = APIRouter()
settings = Settings()


@router.get("/healthz")
async def healthz():
    return {"status": "ok"}


async def schema_version() -> int | None:
    """The highest applied migration, or None when the database or the table is missing."""
    from sqlalchemy import text
    from src.database import engine
    try:
        async with engine.connect() as conn:
            return (await conn.execute(text("SELECT max(version) FROM schema_migrations"))).scalar()
    except Exception:
        return None


@router.get("/readyz")
async def readyz():
    import httpx
    from fastapi.responses import JSONResponse
    from src.migrate import REQUIRED_SCHEMA

    version = await schema_version()
    checks = {"schema": version is not None and version >= REQUIRED_SCHEMA}
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get(f"{settings.inventory_api_url}/healthz")
            checks["inventory_api"] = resp.status_code == 200
    except Exception:
        checks["inventory_api"] = False

    ready = all(checks.values())
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"status": "ready" if ready else "not ready", "schema_version": version, "checks": checks},
    )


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
