"""TransPlan Phase 2 — FastAPI application.

Serves both the API and the static frontend on a single port.
This eliminates CORS issues and simplifies the launcher.
"""
import logging
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

# Ensure backend/ is on sys.path so bare imports (config, routers, etc.)
# work whether running as `backend.main:app` from repo root or
# `main:app` from backend/.
_BACKEND_DIR = str(Path(__file__).parent)
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from config import ALLOWED_ORIGINS, DATA_DIR, VERSION
from middleware.rate_limit import rate_limit
from routers import centers, cron, equity, health, score, sensitivity, shutdown, simulate, spatial, tier, trends, validation, what_if, rank_stability, multi_listing, weight_range
from routers.api_v1 import include_v1_routers
from security import CORS_ORIGIN_REGEX, SecurityHeadersMiddleware, docs_urls
from services.data_loader import load_all

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

# Repo root is one level above backend/
REPO_ROOT: Path = Path(__file__).parent.parent

# True when running on Vercel (production). Gates docs exposure (#247).
_IS_PROD: bool = bool(os.environ.get("VERCEL"))
_DOCS_URL, _REDOC_URL, _OPENAPI_URL = docs_urls(_IS_PROD)

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Load data at startup; yield for request handling."""
    load_all()
    logger.info("TransPlan backend ready — version %s", VERSION)
    yield


app = FastAPI(
    title="TransPlan API",
    version=VERSION,
    description=(
        "Probabilistic transplant wait-time forecasting engine with Monte Carlo, "
        "Bayesian, and MCMC inference. Provides per-city transplant probabilities, "
        "competing risks, sensitivity analysis, equity audits, and spatial interpolation "
        "across 248 US transplant centers.\n\n"
        "**Public API:** All endpoints available under `/api/v1/` with rate limiting.\n"
        "**Authentication:** Optional — set `TRANSPLAN_API_KEYS` env var and pass "
        "`X-Api-Key` header for higher rate limits.\n\n"
        "Contact: contact@rivir.social"
    ),
    lifespan=lifespan,
    docs_url=_DOCS_URL,
    redoc_url=_REDOC_URL,
    openapi_url=_OPENAPI_URL,
)

# Baseline security headers on every response (#250).
app.add_middleware(SecurityHeadersMiddleware)

# CORS kept as fallback for separate frontend/backend dev setups.
# Origin policy is restricted to this project's domains/preview URLs
# (transplan.vercel.app, transplan-<hash>-<team>.vercel.app) rather than any
# Vercel user's subdomain (#215/#248). Production traffic is same-origin via
# vercel.json rewrites, so this only affects preview deployments.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=CORS_ORIGIN_REGEX,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Api-Key"],
)

# --- Global exception handlers (#86) ---

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """Return structured 422 JSON instead of raw Pydantic traces."""
    errors = []
    for err in exc.errors():
        loc = " -> ".join(str(loc_part) for loc_part in err["loc"])
        errors.append(f"{loc}: {err['msg']}")
    return JSONResponse(
        status_code=422,
        content={"error": "validation_error", "detail": "; ".join(errors)},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Catch-all: log full traceback server-side, return generic 500 to client."""
    logger.exception("Unhandled exception on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"error": "internal_error", "detail": "An internal error occurred. See server logs."},
    )


# Rate-limit dependencies for the unprefixed (production) routes (#245).
# These are the paths the frontend and Vercel rewrites actually use, so they
# must be throttled too — not just the /api/v1/* copies. Ops endpoints
# (health/tier) stay unthrottled for keepalive polling.
_sim_deps = [Depends(rate_limit("simulation"))]
_data_deps = [Depends(rate_limit("data"))]
_spatial_deps = [Depends(rate_limit("spatial"))]

app.include_router(health.router, tags=["ops"])
app.include_router(tier.router, tags=["ops"])
app.include_router(cron.router, tags=["ops"])
if not os.environ.get("VERCEL"):
    app.include_router(shutdown.router, tags=["ops"])
app.include_router(simulate.router, tags=["simulation"], dependencies=_sim_deps)
app.include_router(sensitivity.router, tags=["simulation"], dependencies=_sim_deps)
app.include_router(equity.router, tags=["simulation"], dependencies=_sim_deps)
app.include_router(what_if.router, tags=["simulation"], dependencies=_sim_deps)
app.include_router(rank_stability.router, tags=["simulation"], dependencies=_sim_deps)
app.include_router(weight_range.router, tags=["simulation"], dependencies=_sim_deps)
app.include_router(multi_listing.router, tags=["simulation"], dependencies=_sim_deps)
app.include_router(trends.router, tags=["trends"], dependencies=_data_deps)
app.include_router(centers.router, tags=["centers"], dependencies=_data_deps)
app.include_router(spatial.router, tags=["spatial"], dependencies=_spatial_deps)
app.include_router(score.router, tags=["scoring"], dependencies=_sim_deps)
app.include_router(validation.router, tags=["validation"], dependencies=_sim_deps)

# Public REST API v1 — all endpoints under /api/v1/ with rate limiting (#24)
include_v1_routers(app)


# ---------------------------------------------------------------------------
# Safe static file serving — blocks access to sensitive paths (issue #50)
# ---------------------------------------------------------------------------

class SafeStaticFiles(StaticFiles):
    """StaticFiles subclass that blocks access to backend code, dotfiles, and secrets."""

    _BLOCKED_DIRS = frozenset({
        "backend", "scripts", "docs", "node_modules",
        "__pycache__", ".venv", ".git", ".github", ".claude",
    })
    _BLOCKED_ROOT_FILES = frozenset({
        "package.json", "package-lock.json",
        ".gitignore", ".env", ".env.local", ".env.production",
    })

    async def get_response(self, path: str, scope: Scope):
        parts = path.strip("/").split("/")
        # Block dotfiles and dotdirs ("." is Starlette's internal path for "/")
        if any(p.startswith(".") for p in parts if p and p != "."):
            return PlainTextResponse("Not Found", status_code=404)
        # Block sensitive directories
        if parts[0] in self._BLOCKED_DIRS:
            return PlainTextResponse("Not Found", status_code=404)
        # Block sensitive root-level files
        if len(parts) == 1 and parts[0] in self._BLOCKED_ROOT_FILES:
            return PlainTextResponse("Not Found", status_code=404)
        # Block Python/YAML/config files anywhere in tree
        if path.endswith((".py", ".pyc", ".yml", ".yaml", ".toml", ".cfg")):
            return PlainTextResponse("Not Found", status_code=404)

        response = await super().get_response(path, scope)
        # #363: this dev server sent no cache directives, so browsers cached
        # JS and CSS aggressively and kept running the previous version after
        # an edit. That silently invalidates local verification — a fix looks
        # like it did not work, or worse, a broken change looks fine.
        # Production sets the same no-cache header via vercel.json.
        if path.endswith((".js", ".css", ".html")) or path.endswith("/"):
            response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response


# Serve frontend files from repo root with sensitive-path blocking.
# Mounted AFTER API routes so API endpoints take priority.
# On Vercel, static files are served by the CDN — skip the mount.
if not os.environ.get("VERCEL"):
    app.mount("/", SafeStaticFiles(directory=str(REPO_ROOT), html=True), name="static")
