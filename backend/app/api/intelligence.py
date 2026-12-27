"""REST API router for conversation intelligence, tasks, questions, and user profile."""

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from app.core.logging import logger
from app.intelligence.intelligence_manager import intelligence_manager
from app.intelligence.models import (
    ConversationTopic,
    ExtractedQuestion,
    ExtractedTask,
    IntelligenceStatusResponse,
    TaskStatus,
    UserProfileConfig,
)

router = APIRouter(prefix="/intelligence", tags=["Intelligence"])


class TaskStatusUpdateRequest(BaseModel):
    """Payload to update an extracted task's status or details."""
    status: Optional[TaskStatus] = None
    deadline_text: Optional[str] = None


@router.get("/status", response_model=IntelligenceStatusResponse)
def get_intelligence_status() -> IntelligenceStatusResponse:
    """Retrieve operational status and count metrics of the conversation intelligence engine."""
    return intelligence_manager.get_status()


@router.get("/tasks", response_model=List[ExtractedTask])
def list_tasks() -> List[ExtractedTask]:
    """Retrieve all structured action items and tasks extracted from the conversation."""
    return intelligence_manager.get_tasks()


@router.patch("/tasks/{task_id}", response_model=ExtractedTask)
def update_task(task_id: str, req: TaskStatusUpdateRequest) -> ExtractedTask:
    """Update lifecycle status or deadline of an extracted task."""
    task = intelligence_manager.context.get_task(task_id)
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task '{task_id}' not found.",
        )
    if req.status is not None:
        task.status = req.status
    if req.deadline_text is not None:
        task.deadline_text = req.deadline_text
    intelligence_manager.context.register_task(task)
    return task


@router.get("/questions", response_model=List[ExtractedQuestion])
def list_questions() -> List[ExtractedQuestion]:
    """Retrieve all conversation questions and their answer resolution states."""
    return intelligence_manager.get_questions()


@router.get("/topics", response_model=List[ConversationTopic])
def list_topics() -> List[ConversationTopic]:
    """Retrieve discussion topics tracked in the active session."""
    return intelligence_manager.get_topics()


@router.get("/insights")
def get_conversation_insights() -> Dict[str, Any]:
    """Unified snapshot of tasks, questions, and discussion topics."""
    return {
        "status": intelligence_manager.get_status().model_dump(),
        "tasks": [t.model_dump() for t in intelligence_manager.get_tasks()],
        "questions": [q.model_dump() for q in intelligence_manager.get_questions()],
        "topics": [top.model_dump() for top in intelligence_manager.get_topics()],
    }


@router.get("/user-profile", response_model=UserProfileConfig)
def get_user_profile() -> UserProfileConfig:
    """Retrieve the current local user identity and alias configuration."""
    return intelligence_manager.user_profile


@router.patch("/user-profile", response_model=UserProfileConfig)
def update_user_profile(profile: UserProfileConfig) -> UserProfileConfig:
    """Update preferred name and vocative aliases for addressee resolution."""
    from app.services.preferences_store import save_preferences
    save_preferences("identity", profile.model_dump())
    return intelligence_manager.update_user_profile(profile)


@router.post("/reset")
def reset_intelligence() -> Dict[str, str]:
    """Reset all conversation intelligence state for a new session."""
    intelligence_manager.reset()
    return {"status": "ok", "message": "Conversation intelligence state reset"}

