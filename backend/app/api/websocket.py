"""WebSocket router for real-time frontend events and status synchronization."""

import json
import time
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ValidationError

from app.attention.attention_manager import attention_manager
from app.audio.audio_manager import audio_manager
from app.intelligence.intelligence_manager import intelligence_manager
from app.transcription.transcription_manager import transcription_manager
from app.core.config import settings
from app.core.logging import logger
from app.core.local_access import WS_PROTOCOL, allowed_origin, protected, valid_token
from app.services.connection_manager import manager

router = APIRouter(tags=["WebSocket"])


class WebSocketMessage(BaseModel):
    """Schema for validating inbound WebSocket messages."""
    type: str
    payload: dict = {}


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """Primary WebSocket connection for real-time desktop communication."""
    protocol = None
    if protected():
        offered = websocket.scope.get("subprotocols", [])
        host = websocket.headers.get("host", "").split(":", 1)[0]
        if (host not in {"127.0.0.1", "localhost"} or not allowed_origin(websocket.headers.get("origin"))
                or len(offered) != 2 or offered[0] != WS_PROTOCOL or not valid_token(offered[1])):
            await websocket.close(code=1008)
            return
        protocol = WS_PROTOCOL
    connected = await manager.connect(websocket, subprotocol=protocol)
    if not connected:
        return

    # Send initial welcome / handshake confirmation
    await manager.send_personal_message(
        {
            "type": "connection_established",
            "payload": {
                "server": settings.APP_NAME,
                "version": settings.APP_VERSION,
                "timestamp": time.time(),
                "status": "ready",
            },
        },
        websocket,
    )

    try:
        while True:
            raw_data = await websocket.receive_text()
            
            # Parse and validate incoming payload
            try:
                parsed_json = json.loads(raw_data)
                msg = WebSocketMessage.model_validate(parsed_json)
            except (json.JSONDecodeError, ValidationError):
                logger.warning("Invalid WebSocket message received")
                await manager.send_personal_message(
                    {
                        "type": "error",
                        "payload": {
                            "error": "Invalid message format. Expected JSON with 'type' and optional 'payload'.",
                        },
                    },
                    websocket,
                )
                continue

            # Handle ping / heartbeat
            if msg.type == "ping":
                client_time = msg.payload.get("timestamp", time.time())
                await manager.send_personal_message(
                    {
                        "type": "pong",
                        "payload": {
                            "client_timestamp": client_time,
                            "server_timestamp": time.time(),
                        },
                    },
                    websocket,
                )
            elif msg.type == "status_request":
                await manager.send_personal_message(
                    {
                        "type": "status_response",
                        "payload": {
                            "status": "healthy",
                            "active_connections": manager.connection_count,
                            "timestamp": time.time(),
                        },
                    },
                    websocket,
                )
            elif msg.type == "audio_status_request":
                await manager.send_personal_message(
                    {
                        "type": "audio_status",
                        "payload": audio_manager.get_status().model_dump(),
                    },
                    websocket,
                )
            elif msg.type == "transcription_status_request":
                await manager.send_personal_message(
                    {
                        "type": "transcription_status",
                        "payload": transcription_manager.get_status().model_dump(),
                    },
                    websocket,
                )
            elif msg.type == "transcription_metrics_request":
                await manager.send_personal_message(
                    {
                        "type": "transcription_metrics",
                        "payload": transcription_manager.get_metrics().model_dump(),
                    },
                    websocket,
                )
            elif msg.type == "speakers_request":
                speakers = transcription_manager.speaker_manager.get_speakers()
                await manager.send_personal_message(
                    {
                        "type": "speakers_response",
                        "payload": {
                            "speakers": [s.model_dump() for s in speakers],
                        },
                    },
                    websocket,
                )
            elif msg.type == "speaker_rename":
                speaker_id = msg.payload.get("speaker_id", "")
                display_name = msg.payload.get("display_name", "")
                updated = transcription_manager.speaker_manager.rename_speaker(speaker_id, display_name)
                if updated:
                    # Broadcast update to all connected clients
                    await manager.broadcast(
                        {
                            "type": "speaker_updated",
                            "payload": updated.model_dump(),
                        }
                    )
                else:
                    await manager.send_personal_message(
                        {
                            "type": "error",
                            "payload": {
                                "error": f"Failed to rename speaker '{speaker_id}'",
                            },
                        },
                        websocket,
                    )
            elif msg.type == "diarization_status_request":
                await manager.send_personal_message(
                    {
                        "type": "diarization_status",
                        "payload": transcription_manager.speaker_manager.get_status().model_dump(),
                    },
                    websocket,
                )
            elif msg.type == "intelligence_status_request":
                await manager.send_personal_message(
                    {
                        "type": "intelligence_status",
                        "payload": intelligence_manager.get_status().model_dump(),
                    },
                    websocket,
                )
            elif msg.type == "tasks_request":
                await manager.send_personal_message(
                    {
                        "type": "tasks_response",
                        "payload": {
                            "tasks": [t.model_dump() for t in intelligence_manager.get_tasks()],
                        },
                    },
                    websocket,
                )
            elif msg.type == "questions_request":
                await manager.send_personal_message(
                    {
                        "type": "questions_response",
                        "payload": {
                            "questions": [q.model_dump() for q in intelligence_manager.get_questions()],
                        },
                    },
                    websocket,
                )
            elif msg.type == "topics_request":
                await manager.send_personal_message(
                    {
                        "type": "topics_response",
                        "payload": {
                            "topics": [top.model_dump() for top in intelligence_manager.get_topics()],
                        },
                    },
                    websocket,
                )
            elif msg.type == "attention_status_request":
                await manager.send_personal_message(
                    {
                        "type": "attention_status",
                        "payload": attention_manager.get_status().model_dump(),
                    },
                    websocket,
                )
            elif msg.type == "attention_events_request":
                limit = int(msg.payload.get("limit", 50))
                await manager.send_personal_message(
                    {
                        "type": "attention_events_response",
                        "payload": {
                            "events": [e.model_dump() for e in attention_manager.get_events(limit=limit)],
                        },
                    },
                    websocket,
                )
            elif msg.type == "attention_acknowledge":
                event_id = msg.payload.get("event_id", "")
                ack_ev = attention_manager.acknowledge_event(event_id)
                if ack_ev:
                    await manager.send_personal_message(
                        {
                            "type": "attention_event_acknowledged",
                            "payload": ack_ev.model_dump(),
                        },
                        websocket,
                    )
            elif msg.type == "attention_dismiss":
                event_id = msg.payload.get("event_id", "")
                dism_ev = attention_manager.dismiss_event(event_id)
                if dism_ev:
                    await manager.send_personal_message(
                        {
                            "type": "attention_event_updated",
                            "payload": dism_ev.model_dump(),
                        },
                        websocket,
                    )
            elif msg.type == "attention_summary_request":
                tasks = intelligence_manager.get_tasks()
                questions = intelligence_manager.get_questions()
                summary = attention_manager.get_summary(tasks=tasks, questions=questions)
                await manager.send_personal_message(
                    {
                        "type": "attention_summary_response",
                        "payload": summary.model_dump(),
                    },
                    websocket,
                )
            elif msg.type == "notification_delivered":
                event_id = msg.payload.get("event_id", "")
                native_id = msg.payload.get("native_id")
                deliv_ev = attention_manager.record_notification_delivered(event_id, native_id=native_id)
                if deliv_ev:
                    await manager.send_personal_message(
                        {
                            "type": "attention_event_delivered",
                            "payload": deliv_ev.model_dump(),
                        },
                        websocket,
                    )
            elif msg.type == "notification_failed":
                event_id = msg.payload.get("event_id", "")
                err_msg = msg.payload.get("error", "Unknown error")
                failed_ev = attention_manager.record_notification_failed(event_id, error=err_msg)
                if failed_ev:
                    await manager.send_personal_message(
                        {
                            "type": "attention_event_failed",
                            "payload": failed_ev.model_dump(),
                        },
                        websocket,
                    )
            elif msg.type == "notification_status_request":
                await manager.send_personal_message(
                    {
                        "type": "notification_status",
                        "payload": attention_manager.get_notification_status().model_dump(),
                    },
                    websocket,
                )
            elif msg.type == "echo":
                await manager.send_personal_message(
                    {
                        "type": "echo_response",
                        "payload": msg.payload,
                    },
                    websocket,
                )
            else:
                logger.info("Received message with type: %s", msg.type)
                await manager.send_personal_message(
                    {
                        "type": "ack",
                        "payload": {
                            "acknowledged_type": msg.type,
                            "timestamp": time.time(),
                        },
                    },
                    websocket,
                )

    except WebSocketDisconnect:
        manager.disconnect(websocket)
        logger.info("Client disconnected normally from /ws")
    except Exception as exc:
        logger.error("Unexpected error in WebSocket loop: %s", exc)
        manager.disconnect(websocket)
