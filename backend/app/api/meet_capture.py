"""Single-use pairing and local PCM ingest for the Chrome Meet companion."""

import asyncio

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from app.audio.audio_manager import audio_manager
from app.core.logging import logger
from app.transcription.models import TranscriptionConfiguration
from app.transcription.parakeet_engine import PARAKEET_MODEL
from app.transcription.transcription_manager import transcription_manager

router = APIRouter(prefix="/meet", tags=["Meet capture"])
EXTENSION_ORIGIN = "chrome-extension://oafpgajbinknlejpefiehfnelphoilcc"


@router.post("/pair")
def pair():
    with transcription_manager.session_lock:
        if transcription_manager.get_status().active or audio_manager.get_status().active:
            raise HTTPException(409, "Stop the current listening session first.")
        return {"code": audio_manager.issue_meet_code(), "expires_in": 120}


def start_meet(code: str, owner: object) -> bool:
    with transcription_manager.session_lock:
        if transcription_manager.get_status().active or not audio_manager.claim_meet(code, owner):
            return False
        try:
            config = TranscriptionConfiguration(model_size=PARAKEET_MODEL, language="en")
            transcription_manager.start(config_override=config, meet_owner=owner)
            return True
        except Exception:
            transcription_manager.stop_and_clear()
            raise


def stop_meet(owner: object) -> None:
    with transcription_manager.session_lock:
        if audio_manager.owns_meet(owner):
            transcription_manager.stop_and_clear()


@router.websocket("/pcm")
async def meet_pcm(socket: WebSocket):
    if (
        socket.headers.get("origin") != EXTENSION_ORIGIN
        or socket.headers.get("host", "").split(":")[0] != "127.0.0.1"
        or socket.client is None
        or socket.client.host != "127.0.0.1"
    ):
        await socket.close(code=1008)
        return
    await socket.accept()
    owner = object()
    try:
        code = await asyncio.wait_for(socket.receive_text(), 4)
        if not await run_in_threadpool(start_meet, code, owner):
            await socket.close(code=1008)
            return
        await socket.send_text("ready")
        while audio_manager.owns_meet(owner):
            frame = await asyncio.wait_for(socket.receive_bytes(), 4)
            if len(frame) != 3200 or not audio_manager.push_meet(owner, frame):
                break
        await socket.close()
    except WebSocketDisconnect:
        return
    except asyncio.TimeoutError:
        await socket.close(code=1008)
    except KeyError:
        await socket.close(code=1003)
    except Exception:
        logger.exception("Meet tab connection failed")
        await socket.close(code=1011)
    finally:
        await run_in_threadpool(stop_meet, owner)

