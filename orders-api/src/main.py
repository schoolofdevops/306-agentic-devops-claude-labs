import logging
from contextlib import asynccontextmanager
import time
from fastapi import FastAPI, Request
from prometheus_client import Counter, Histogram, make_asgi_app
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from src.config import Settings
from src.health import router as health_router

settings = Settings()
logging.basicConfig(level=getattr(logging, settings.log_level))
logger = logging.getLogger("orders-api")


REQUESTS = Counter("http_requests_total", "HTTP responses sent", ["method", "route", "status"])
LATENCY = Histogram("http_request_duration_seconds", "Time from request to response", ["method", "route"])


# Create the failure series at 0 so the first error is an increase Prometheus can see (rate() needs two samples).
for _status in ("200", "201", "500", "503"):
    REQUESTS.labels("POST", "/api/v1/orders", _status)


def _route(request: Request) -> str:
    route = request.scope.get("route")
    return getattr(route, "path", None) or "unmatched"


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("orders-api %s starting; run `python -m src.migrate` before first start", settings.app_version)
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="orders-api", version=settings.app_version, lifespan=lifespan)

    @app.middleware("http")
    async def metrics_middleware(request: Request, call_next):
        start = time.perf_counter()
        status = "500"
        try:
            response = await call_next(request)
            status = str(response.status_code)
            return response
        finally:  # an exception that escapes is counted as 500, then propagates
            route = _route(request)
            REQUESTS.labels(request.method, route, status).inc()
            LATENCY.labels(request.method, route).observe(time.perf_counter() - start)

    app.mount("/metrics", make_asgi_app())
    app.include_router(health_router)

    from src.routes import router as api_router
    app.include_router(api_router)

    static_dir = Path(__file__).parent.parent / "static"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    from starlette.responses import FileResponse

    @app.get("/")
    async def dashboard():
        return FileResponse(str(static_dir / "index.html"))

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("src.main:app", host="0.0.0.0", port=settings.port, reload=True)
