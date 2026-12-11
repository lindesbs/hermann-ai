from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.deps import require_token
from app.api.routes import (
    approvals,
    automation,
    chat,
    connections,
    conversations,
    health,
    knowledge,
    mcp_servers,
    memories,
    notification_channels,
    projects,
    speech,
    tasks,
)
from app.core.config import settings
from app.integrations.nextcloud import NextcloudError
from app.mcp_server import http_app as mcp_http_app
from app.mcp_server import session_manager as mcp_session_manager


@asynccontextmanager
async def lifespan(_: FastAPI):
    async with mcp_session_manager.run():  # Hermann als MCP-Server unter /mcp (ADR-0012)
        yield


app = FastAPI(title="Hermann", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(NextcloudError)
async def _nextcloud_error(request: Request, exc: NextcloudError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=exc.status_code)


PREFIX = "/api/v1"
app.include_router(health.router, prefix=PREFIX, tags=["health"])  # ohne Token
protected = [Depends(require_token)]
app.include_router(chat.router, prefix=PREFIX, tags=["chat"], dependencies=protected)
app.include_router(conversations.router, prefix=PREFIX, tags=["conversations"], dependencies=protected)
app.include_router(approvals.router, prefix=PREFIX, tags=["approvals"], dependencies=protected)
app.include_router(memories.router, prefix=PREFIX, tags=["memories"], dependencies=protected)
app.include_router(speech.router, prefix=PREFIX, tags=["speech"], dependencies=protected)
app.include_router(tasks.router, prefix=PREFIX, tags=["tasks"], dependencies=protected)
app.include_router(knowledge.router, prefix=PREFIX, tags=["knowledge"], dependencies=protected)
app.include_router(connections.router, prefix=PREFIX, tags=["connections"], dependencies=protected)
app.include_router(projects.router, prefix=PREFIX, tags=["projects"], dependencies=protected)
app.include_router(automation.router, prefix=PREFIX, tags=["automation"], dependencies=protected)
app.include_router(notification_channels.router, prefix=PREFIX, tags=["notifications"], dependencies=protected)
app.include_router(mcp_servers.router, prefix=PREFIX, tags=["mcp"], dependencies=protected)
app.mount("/mcp", mcp_http_app)  # prüft das API-Token selbst
