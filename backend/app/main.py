from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.deps import require_token
from app.api.routes import approvals, chat, conversations, health, memories, speech
from app.core.config import settings

app = FastAPI(title="Hermann", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])

PREFIX = "/api/v1"
app.include_router(health.router, prefix=PREFIX, tags=["health"])  # ohne Token
protected = [Depends(require_token)]
app.include_router(chat.router, prefix=PREFIX, tags=["chat"], dependencies=protected)
app.include_router(conversations.router, prefix=PREFIX, tags=["conversations"], dependencies=protected)
app.include_router(approvals.router, prefix=PREFIX, tags=["approvals"], dependencies=protected)
app.include_router(memories.router, prefix=PREFIX, tags=["memories"], dependencies=protected)
app.include_router(speech.router, prefix=PREFIX, tags=["speech"], dependencies=protected)
