from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api import accounts, chat, commerce, group
from .config import ROOT
from .errors import TwiggyError
from .mcp_server import mcp, mcp_app
from .seed import seed
from .services.catalog import catalog

DIST = ROOT / "frontend" / "dist"
STATUS = {"RESTAURANT_NOT_FOUND": 404, "DISH_NOT_FOUND": 404, "ORDER_NOT_FOUND": 404, "NOT_IN_CART": 404,
          "GROUP_NOT_FOUND": 404, "NOT_A_MEMBER": 403}


@asynccontextmanager
async def lifespan(_: FastAPI):
    seed()
    catalog()  # warm the cache before the first request
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Twiggy Commerce API", lifespan=lifespan)
# Auth is a bearer header, never a cookie, so any origin may call without risking CSRF.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
                   expose_headers=["Mcp-Session-Id", "WWW-Authenticate"])


@app.exception_handler(TwiggyError)
async def rule_violation(_: Request, e: TwiggyError):
    return JSONResponse(e.as_dict(), status_code=STATUS.get(e.code, 409))


@app.get("/healthz")
def healthz():
    """For the uptime ping. Must not touch the database, or Neon would never sleep."""
    return {"ok": True}


for module in (accounts, commerce, group, chat):
    app.include_router(module.router)

if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    @app.get("/g/{code}", include_in_schema=False)
    def index(code: str = ""):
        return FileResponse(DIST / "index.html")

# Last, because a mount at "/" matches everything. It serves /mcp.
app.mount("/", mcp_app)
