"""Real-time progress via Valkey pub/sub and SSE."""

import asyncio
import json
import os
from uuid import UUID

import valkey
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.auth import verify_project_key
from services.api.crud import get_document
from services.api.database import get_db

router = APIRouter(prefix="/documents/{document_id}/progress", tags=["progress"])

_valkey_client: valkey.Valkey | None = None


def get_valkey_client() -> valkey.Valkey:
    global _valkey_client
    if _valkey_client is None:
        _valkey_client = valkey.from_url(
            os.getenv("VALKEY_URL", "redis://localhost:6379/0")
        )
    return _valkey_client


def publish_progress(document_id: str, event: dict) -> None:
    """Publish a progress event from workers."""
    client = get_valkey_client()
    channel = f"document:{document_id}:progress"
    client.publish(channel, json.dumps(event))


async def verify_progress_auth(
    document_id: UUID,
    token: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Verify the project API key passed as an SSE query token."""
    document = await get_document(db, document_id)
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    if token is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing token",
        )
    verify_project_key(
        document.project_id,
        HTTPAuthorizationCredentials(scheme="Bearer", credentials=token),
    )


async def event_generator(document_id: str):
    client = get_valkey_client()
    pubsub = client.pubsub()
    channel = f"document:{document_id}:progress"
    pubsub.subscribe(channel)

    try:
        # Send initial connection event
        yield f"data: {json.dumps({'type': 'connected', 'document_id': document_id})}\n\n"

        while True:
            message = await asyncio.to_thread(
                pubsub.get_message, ignore_subscribe_messages=True, timeout=1.0
            )
            if message and message["type"] == "message":
                data = message["data"]
                if isinstance(data, bytes):
                    data = data.decode("utf-8")
                yield f"data: {data}\n\n"
            await asyncio.sleep(0.1)
    finally:
        pubsub.unsubscribe(channel)
        pubsub.close()


@router.get("")
async def progress_stream(
    document_id: str,
    request: Request,
    _=Depends(verify_progress_auth),
):
    return StreamingResponse(
        event_generator(document_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
