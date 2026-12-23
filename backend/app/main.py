"""AgentDesk application: one FastAPI process serving the dashboard, the REST API, the demo website,
the agent-ready files and (through the gateway in backend/mcp) the MCP server."""
import contextlib
import logging
import sys
import uuid
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mcp"))  # backend/mcp holds the MCP package

from agentdesk_mcp.server import McpGateway, mcp_server  # noqa: E402

from app.api.routes import router as api_router  # noqa: E402
from app.config import FRONTEND_DIR, get_settings  # noqa: E402
from app.errors import AppError  # noqa: E402
from app.web.pages import router as web_router  # noqa: E402

logging.basicConfig(level=logging.INFO, format='{"ts":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}')
log = logging.getLogger("agentdesk")
settings = get_settings()
if settings.is_production and settings.production_problems():
    raise RuntimeError("Refusing to start with unsafe production settings: " + "; ".join(settings.production_problems()))


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI):
    async with mcp_server.session_manager.run():
        yield


app = FastAPI(title="AgentDesk", version=settings.app_version, lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(SessionMiddleware, secret_key=settings.session_secret, session_cookie="agentdesk_session",
                   same_site="lax", https_only=settings.app_url.startswith("https://"), max_age=7 * 24 * 3600)
app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR / "static")), name="static")
app.include_router(api_router)
app.include_router(web_router)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if settings.is_production:
        response.headers.setdefault("Strict-Transport-Security", "max-age=63072000; includeSubDomains")
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


def _error(code: str, message: str, status: int, details=None) -> JSONResponse:
    request_id = str(uuid.uuid4())
    if status >= 500:
        log.error("request_id=%s code=%s", request_id, code)
    return JSONResponse({"error": {"code": code, "message": message, "details": details or {},
                                   "request_id": request_id}}, status_code=status)


@app.exception_handler(AppError)
async def app_error(_: Request, exc: AppError):
    return _error(exc.code, exc.message, exc.http_status, exc.details)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    issues = [{"path": ".".join(str(p) for p in e["loc"]), "message": e["msg"]} for e in exc.errors()]
    return _error("VALIDATION_ERROR", "The request is not valid.", 400, {"issues": issues})


@app.exception_handler(Exception)
async def unexpected(_: Request, exc: Exception):
    log.exception("unhandled error: %s", exc)
    return _error("INTERNAL_ERROR", "Something went wrong.", 500)


asgi = McpGateway(app)  # run with: uvicorn app.main:asgi
