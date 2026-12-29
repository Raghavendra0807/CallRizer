"""Optional, opt-in OpenAI-compatible AI service (Groq GPT-OSS 120B, OpenAI, OpenRouter, Ollama).

Strictly disabled by default so CallRizer makes zero outbound network calls unless
the user explicitly enables cloud/local LLM assistance and supplies a key (or local URL).
All transcript/context calls degrade gracefully to instant deterministic fallbacks on error.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, Field

from app.services.preferences_store import read_preferences, save_preferences
from app.transcription.models import TranscriptSegment

logger = logging.getLogger(__name__)

PROVIDER_PRESETS: Dict[str, Dict[str, str]] = {
    "groq": {
        "label": "Groq · GPT-OSS 120B (Free tier)",
        "base_url": "https://api.groq.com/openai/v1",
        "model": "openai/gpt-oss-120b",
        "transcription_model": "whisper-large-v3-turbo",
    },
    "groq_fast": {
        "label": "Groq · GPT-OSS 20B (Ultra-fast)",
        "base_url": "https://api.groq.com/openai/v1",
        "model": "openai/gpt-oss-20b",
        "transcription_model": "whisper-large-v3-turbo",
    },
    "openai": {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "transcription_model": "whisper-1",
    },
    "openrouter": {
        "label": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "openai/gpt-oss-120b",
        "transcription_model": "",
    },
    "ollama": {
        "label": "Local Ollama (offline)",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "llama3.2",
        "transcription_model": "",
    },
    "custom": {
        "label": "Custom OpenAI-compatible",
        "base_url": "",
        "model": "",
        "transcription_model": "",
    },
}


class AIConfigStored(BaseModel):
    """Persisted AI configuration stored under preferences.json['ai']."""

    enabled: bool = False
    provider: str = "groq"
    base_url: str = "https://api.groq.com/openai/v1"
    model: str = "openai/gpt-oss-120b"
    transcription_model: str = "whisper-large-v3-turbo"
    reasoning_effort: str = "low"  # "low" | "medium" | "high" for gpt-oss models
    api_key: str = ""
    enable_catch_me_up: bool = True
    enable_reply_coach: bool = True
    enable_executive_recap: bool = True
    enable_alert_refinement: bool = True
    enable_cloud_transcription: bool = True


class AIConfigPublic(BaseModel):
    """Safe public representation of AI config (never exposes raw API keys)."""

    enabled: bool
    provider: str
    base_url: str
    model: str
    transcription_model: str
    reasoning_effort: str
    has_api_key: bool
    using_env_key: bool
    api_key_hint: str
    enable_catch_me_up: bool
    enable_reply_coach: bool
    enable_executive_recap: bool
    enable_alert_refinement: bool
    enable_cloud_transcription: bool
    total_requests: int = 0
    avg_latency_ms: float = 0.0
    last_error: Optional[str] = None
    presets: List[Dict[str, str]] = Field(default_factory=list)


class AIConfigUpdate(BaseModel):
    """Partial update payload for AI configuration."""

    enabled: Optional[bool] = None
    provider: Optional[str] = None
    base_url: Optional[str] = None
    model: Optional[str] = None
    transcription_model: Optional[str] = None
    reasoning_effort: Optional[str] = None
    api_key: Optional[str] = None
    clear_api_key: bool = False
    enable_catch_me_up: Optional[bool] = None
    enable_reply_coach: Optional[bool] = None
    enable_executive_recap: Optional[bool] = None
    enable_alert_refinement: Optional[bool] = None
    enable_cloud_transcription: Optional[bool] = None


def _mask_key(key: str) -> str:
    cleaned = key.strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 8:
        return "••••" + cleaned[-2:]
    prefix = cleaned[:4] if cleaned.startswith(("gsk_", "sk-", "or-")) else ""
    return f"{prefix}••••{cleaned[-4:]}"


def _valid_http_url(url: str) -> bool:
    try:
        parsed = urlparse(url.strip())
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc)
    except Exception:
        return False


def _strip_json_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _parse_json_object(raw: str) -> Optional[Dict[str, Any]]:
    cleaned = _strip_json_fences(raw)
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except ValueError:
        match = re.search(r"\{[\s\S]*\}", cleaned)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else None
        except ValueError:
            return None


def _format_transcript(segments: List[TranscriptSegment], max_chars: int = 8000) -> str:
    lines: List[str] = []
    total = 0
    for seg in reversed(segments):
        speaker = seg.speaker_display_name or ("You" if seg.source == "microphone" else "Speaker")
        line = f"{speaker}: {seg.text.strip()}"
        if total + len(line) + 1 > max_chars:
            break
        lines.append(line)
        total += len(line) + 1
    lines.reverse()
    return "\n".join(lines)


class LLMService:
    """Thread-safe OpenAI-compatible AI client with privacy gate and deterministic fallbacks."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._config = AIConfigStored()
        self._loaded = False
        self._session_brief = ""
        self._total_requests = 0
        self._total_latency_ms = 0.0
        self._last_error: Optional[str] = None

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            saved = read_preferences().get("ai")
            if isinstance(saved, dict):
                try:
                    self._config = AIConfigStored.model_validate(saved)
                except Exception as exc:
                    logger.warning("Ignoring invalid saved AI config: %s", exc)
            self._loaded = True

    def _resolve_api_key(self) -> tuple[str, bool]:
        self._ensure_loaded()
        stored = self._config.api_key.strip()
        if stored:
            return stored, False
        provider = self._config.provider
        if provider in ("groq", "groq_fast"):
            env_key = os.environ.get("GROQ_API_KEY", "").strip()
            if env_key:
                return env_key, True
        elif provider == "openai":
            env_key = os.environ.get("OPENAI_API_KEY", "").strip()
            if env_key:
                return env_key, True
        elif provider == "openrouter":
            env_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
            if env_key:
                return env_key, True
        generic = os.environ.get("CALLRIZER_LLM_API_KEY", "").strip()
        if generic:
            return generic, True
        return "", False

    def _is_key_optional(self) -> bool:
        try:
            host = urlparse(self._config.base_url).hostname or ""
            return self._config.provider == "ollama" or host in {"127.0.0.1", "localhost", "::1"}
        except Exception:
            return False

    def get_public_config(self) -> AIConfigPublic:
        self._ensure_loaded()
        with self._lock:
            key, using_env = self._resolve_api_key()
            avg_ms = (
                round(self._total_latency_ms / self._total_requests, 1)
                if self._total_requests > 0
                else 0.0
            )
            return AIConfigPublic(
                enabled=self._config.enabled,
                provider=self._config.provider,
                base_url=self._config.base_url,
                model=self._config.model,
                transcription_model=self._config.transcription_model,
                reasoning_effort=self._config.reasoning_effort,
                has_api_key=bool(key),
                using_env_key=using_env,
                api_key_hint=_mask_key(key) if key else "",
                enable_catch_me_up=self._config.enable_catch_me_up,
                enable_reply_coach=self._config.enable_reply_coach,
                enable_executive_recap=self._config.enable_executive_recap,
                enable_alert_refinement=self._config.enable_alert_refinement,
                enable_cloud_transcription=self._config.enable_cloud_transcription,
                total_requests=self._total_requests,
                avg_latency_ms=avg_ms,
                last_error=self._last_error,
                presets=[{"id": pid, **meta} for pid, meta in PROVIDER_PRESETS.items()],
            )

    def update_config(self, patch: AIConfigUpdate) -> AIConfigPublic:
        self._ensure_loaded()
        with self._lock:
            data = self._config.model_dump()
            updates = patch.model_dump(exclude_unset=True)
            clear_key = updates.pop("clear_api_key", False)
            raw_key = updates.pop("api_key", None)

            if "provider" in updates and updates["provider"] in PROVIDER_PRESETS:
                preset = PROVIDER_PRESETS[updates["provider"]]
                if "base_url" not in updates and preset["base_url"]:
                    updates["base_url"] = preset["base_url"]
                if "model" not in updates and preset["model"]:
                    updates["model"] = preset["model"]
                if "transcription_model" not in updates:
                    updates["transcription_model"] = preset["transcription_model"]

            if "base_url" in updates and updates["base_url"]:
                if not _valid_http_url(updates["base_url"]):
                    raise ValueError("Base URL must start with http:// or https://")
                updates["base_url"] = updates["base_url"].rstrip("/")

            if "reasoning_effort" in updates and updates["reasoning_effort"] not in {"low", "medium", "high"}:
                raise ValueError("reasoning_effort must be 'low', 'medium', or 'high'")

            data.update({k: v for k, v in updates.items() if v is not None})
            if clear_key:
                data["api_key"] = ""
            elif raw_key is not None and raw_key.strip():
                data["api_key"] = raw_key.strip()

            self._config = AIConfigStored.model_validate(data)
            self._last_error = None
            save_preferences("ai", self._config.model_dump())
        return self.get_public_config()

    def get_session_brief(self) -> str:
        with self._lock:
            return self._session_brief

    def set_session_brief(self, brief: str) -> str:
        with self._lock:
            self._session_brief = brief.strip()[:4000]
            return self._session_brief

    def clear_session_brief(self) -> None:
        with self._lock:
            self._session_brief = ""

    def _can_call_llm(self, feature_flag: Optional[str] = None) -> bool:
        self._ensure_loaded()
        if not self._config.enabled:
            return False
        if feature_flag and not getattr(self._config, feature_flag, True):
            return False
        if not _valid_http_url(self._config.base_url) or not self._config.model.strip():
            return False
        key, _ = self._resolve_api_key()
        return bool(key) or self._is_key_optional()

    def _chat(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float = 0.2,
        max_tokens: int = 800,
        json_mode: bool = False,
        reasoning_effort: Optional[str] = None,
        timeout: float = 20.0,
        force: bool = False,
    ) -> tuple[str, float]:
        """Execute an OpenAI-compatible chat completion using httpx."""
        self._ensure_loaded()
        if not force and not self._config.enabled:
            raise RuntimeError("Cloud AI is disabled. Enable it in Settings → AI Copilot.")
        if not _valid_http_url(self._config.base_url):
            raise RuntimeError("Configure a valid AI API base URL in Settings.")
        if not self._config.model.strip():
            raise RuntimeError("Configure an AI model name in Settings.")

        key, _ = self._resolve_api_key()
        if not key and not self._is_key_optional():
            raise RuntimeError("Add an API key (e.g. a free Groq key) in Settings → AI Copilot.")

        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"

        payload: Dict[str, Any] = {
            "model": self._config.model.strip(),
            "messages": messages,
            "temperature": temperature,
            "max_completion_tokens": max_tokens,
        }
        # Compatibility with providers expecting max_tokens instead of max_completion_tokens
        if "groq.com" not in self._config.base_url and "openai.com" not in self._config.base_url:
            payload.pop("max_completion_tokens", None)
            payload["max_tokens"] = max_tokens
        elif "gpt-oss" in self._config.model.lower():
            payload["reasoning_effort"] = reasoning_effort or self._config.reasoning_effort or "low"

        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        url = f"{self._config.base_url.rstrip('/')}/chat/completions"
        start = time.perf_counter()
        try:
            with httpx.Client(timeout=timeout) as client:
                resp = client.post(url, headers=headers, json=payload)
            elapsed_ms = round((time.perf_counter() - start) * 1000.0, 1)
            if resp.status_code >= 400:
                detail = resp.text[:240]
                try:
                    err_obj = resp.json().get("error", {})
                    if isinstance(err_obj, dict) and err_obj.get("message"):
                        detail = str(err_obj["message"])
                except Exception:
                    pass
                raise RuntimeError(f"AI provider returned HTTP {resp.status_code}: {detail}")
            body = resp.json()
            choices = body.get("choices") or []
            if not choices:
                raise RuntimeError("AI provider returned no completion choices.")
            content = (choices[0].get("message") or {}).get("content") or ""
            with self._lock:
                self._total_requests += 1
                self._total_latency_ms += elapsed_ms
                self._last_error = None
            return content, elapsed_ms
        except Exception as exc:
            with self._lock:
                self._last_error = str(exc)
            raise

    def test_connection(self) -> Dict[str, Any]:
        """Verify provider credentials, model availability, and live round-trip latency."""
        content, latency_ms = self._chat(
            [
                {"role": "system", "content": "Reply with exactly: OK"},
                {"role": "user", "content": "ping"},
            ],
            temperature=0.0,
            max_tokens=16,
            reasoning_effort="low",
            timeout=15.0,
            force=True,
        )
        return {
            "ok": True,
            "provider": self._config.provider,
            "model": self._config.model,
            "latency_ms": latency_ms,
            "reply": content.strip()[:40],
        }

    def catch_me_up(
        self,
        segments: List[TranscriptSegment],
        window_seconds: int = 180,
        user_name: str = "You",
        open_questions: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Summarize the last N seconds (or full call) so the user can rejoin instantly."""
        now = time.time()
        scoped = (
            [s for s in segments if (now - s.created_at) <= window_seconds]
            if window_seconds > 0
            else list(segments)
        )
        if not scoped:
            scoped = list(segments[-8:])

        if not scoped:
            return {
                "engine": "local",
                "model": "deterministic",
                "latency_ms": 0.0,
                "headline": "No speech captured yet.",
                "bullets": ["Start listening or run the demo call simulator to populate context."],
                "waiting_on_you": False,
                "current_speaker": "",
                "suggested_focus": "Waiting for the first utterance.",
                "segment_count": 0,
            }

        last_speaker = scoped[-1].speaker_display_name or ("You" if scoped[-1].source == "microphone" else "Speaker")
        brief = self.get_session_brief()

        if self._can_call_llm("enable_catch_me_up"):
            try:
                transcript_text = _format_transcript(scoped, max_chars=7000)
                sys_prompt = (
                    "You are CallRizer's ultra-concise live meeting copilot. "
                    "Respond ONLY with valid JSON: "
                    '{"headline":"one short sentence","bullets":["max 4 crisp bullets"],'
                    '"waiting_on_you":true|false,"suggested_focus":"one short action"}. '
                    "Be factual and grounded only in the transcript."
                )
                user_prompt = (
                    f"User name: {user_name}\n"
                    f"Meeting brief: {brief or 'None provided'}\n"
                    f"Open questions directed at user: {open_questions or []}\n\n"
                    f"Recent transcript:\n{transcript_text}"
                )
                raw, latency_ms = self._chat(
                    [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}],
                    temperature=0.2,
                    max_tokens=450,
                    json_mode=True,
                    reasoning_effort="low",
                    timeout=18.0,
                )
                parsed = _parse_json_object(raw)
                if parsed:
                    return {
                        "engine": "llm",
                        "model": self._config.model,
                        "latency_ms": latency_ms,
                        "headline": str(parsed.get("headline") or f"{last_speaker} spoke most recently."),
                        "bullets": [str(b) for b in (parsed.get("bullets") or [])][:5],
                        "waiting_on_you": bool(parsed.get("waiting_on_you", bool(open_questions))),
                        "current_speaker": last_speaker,
                        "suggested_focus": str(parsed.get("suggested_focus") or ""),
                        "segment_count": len(scoped),
                    }
            except Exception as exc:
                logger.warning("LLM catch_me_up fallback to local: %s", exc)

        # Deterministic instant local fallback
        bullets = [
            f"{s.speaker_display_name or 'Speaker'}: {s.text.strip()}"
            for s in scoped[-4:]
        ]
        waiting = bool(open_questions)
        return {
            "engine": "local",
            "model": "instant-local",
            "latency_ms": 0.0,
            "headline": (
                f"You have {len(open_questions)} open question(s) waiting for your reply."
                if waiting and open_questions
                else f"Last heard from {last_speaker} ({len(scoped)} recent utterances)."
            ),
            "bullets": bullets,
            "waiting_on_you": waiting,
            "current_speaker": last_speaker,
            "suggested_focus": (
                f"Answer: {open_questions[0]}"
                if waiting and open_questions
                else "No direct question waiting on you right now."
            ),
            "segment_count": len(scoped),
            "fallback_reason": self._last_error if self._config.enabled else None,
        }

    def suggest_replies(
        self,
        alert_text: str,
        speaker_name: str,
        context_snippet: Optional[str],
        segments: List[TranscriptSegment],
        user_name: str = "You",
    ) -> Dict[str, Any]:
        """Draft 2 concise, natural spoken replies to an incoming alert."""
        brief = self.get_session_brief()

        if self._can_call_llm("enable_reply_coach"):
            try:
                transcript_text = _format_transcript(segments[-8:], max_chars=4500)
                sys_prompt = (
                    "You are CallRizer's live call reply coach. "
                    "Draft 2 natural, spoken-out-loud responses the user can say right away (max 1-2 short sentences each), "
                    "plus 1 short talking point. Respond ONLY with valid JSON: "
                    '{"replies":[{"label":"Direct","text":"..."},{"label":"Buy time","text":"..."}],'
                    '"key_point":"..."}'
                )
                user_prompt = (
                    f"User name: {user_name}\n"
                    f"Meeting brief / notes: {brief or 'None provided'}\n"
                    f"Caller: {speaker_name}\n"
                    f"Alert utterance: {alert_text}\n"
                    f"Context right before: {context_snippet or 'None'}\n\n"
                    f"Recent transcript:\n{transcript_text}"
                )
                raw, latency_ms = self._chat(
                    [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}],
                    temperature=0.35,
                    max_tokens=400,
                    json_mode=True,
                    reasoning_effort="low",
                    timeout=15.0,
                )
                parsed = _parse_json_object(raw)
                if parsed and isinstance(parsed.get("replies"), list):
                    return {
                        "engine": "llm",
                        "model": self._config.model,
                        "latency_ms": latency_ms,
                        "replies": [
                            {"label": str(r.get("label") or "Option"), "text": str(r.get("text") or "")}
                            for r in parsed["replies"][:3]
                            if isinstance(r, dict) and r.get("text")
                        ],
                        "key_point": str(parsed.get("key_point") or ""),
                    }
            except Exception as exc:
                logger.warning("LLM suggest_replies fallback to local: %s", exc)

        first = speaker_name.split()[0] if speaker_name else "there"
        return {
            "engine": "local",
            "model": "instant-local",
            "latency_ms": 0.0,
            "replies": [
                {
                    "label": "Direct ack",
                    "text": f"Thanks {first} — I heard that clearly. I'm on it and will share a quick update right after the call.",
                },
                {
                    "label": "Buy time",
                    "text": f"Got it, {first} — give me two minutes to double-check the details and I'll drop an update in chat.",
                },
            ],
            "key_point": (
                "Enable Groq GPT-OSS 120B in Settings → AI Copilot for context-aware spoken drafts."
                if not self._config.enabled
                else f"Using fallback ({self._last_error or 'provider unavailable'})."
            ),
        }

    def generate_executive_recap(
        self,
        recap_data: Dict[str, Any],
        segments: List[TranscriptSegment],
        user_name: str = "You",
    ) -> Dict[str, Any]:
        """Generate an executive meeting recap, Slack post, and follow-up email draft."""
        brief = self.get_session_brief()
        tasks = recap_data.get("tasks") or []
        decisions = recap_data.get("decisions") or []
        questions = recap_data.get("questions") or []

        if self._can_call_llm("enable_executive_recap") and segments:
            try:
                transcript_text = _format_transcript(segments, max_chars=12000)
                sys_prompt = (
                    "You are CallRizer's executive meeting analyst. "
                    "Produce a crisp, factual post-call recap strictly grounded in the transcript. "
                    "Respond ONLY with valid JSON: "
                    '{"headline":"1 sentence summary","highlights":["3-5 concise bullets"],'
                    '"risks":["0-3 risks or open blockers"],"slack_post":"ready-to-paste Slack summary",'
                    '"email_subject":"short subject","email_body":"concise follow-up email"}'
                )
                user_prompt = (
                    f"User name: {user_name}\n"
                    f"Meeting brief: {brief or 'None provided'}\n"
                    f"Detected tasks: {[t.get('title') for t in tasks]}\n"
                    f"Detected decisions: {[d.get('summary') for d in decisions]}\n"
                    f"Open questions: {[q.get('text') for q in questions if not q.get('is_answered')]}\n\n"
                    f"Transcript:\n{transcript_text}"
                )
                raw, latency_ms = self._chat(
                    [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}],
                    temperature=0.25,
                    max_tokens=1100,
                    json_mode=True,
                    reasoning_effort="medium",
                    timeout=35.0,
                )
                parsed = _parse_json_object(raw)
                if parsed:
                    return {
                        "engine": "llm",
                        "model": self._config.model,
                        "latency_ms": latency_ms,
                        "headline": str(parsed.get("headline") or "Call summary ready."),
                        "highlights": [str(x) for x in (parsed.get("highlights") or [])][:6],
                        "risks": [str(x) for x in (parsed.get("risks") or [])][:4],
                        "slack_post": str(parsed.get("slack_post") or ""),
                        "email_subject": str(parsed.get("email_subject") or "Follow-up notes"),
                        "email_body": str(parsed.get("email_body") or ""),
                    }
            except Exception as exc:
                logger.warning("LLM executive recap fallback to local: %s", exc)

        # Deterministic local executive recap
        decision_lines = [d.get("summary", "") for d in decisions if d.get("summary")]
        task_lines = [
            f"{t.get('title')} ({t.get('assigned_to', {}).get('display_name', 'Team')})"
            + (f" — due {t.get('deadline_text')}" if t.get("deadline_text") else "")
            for t in tasks
        ]
        open_q_lines = [q.get("text", "") for q in questions if not q.get("is_answered")]
        highlights = (
            [f"Decision: {d}" for d in decision_lines[:3]]
            + [f"Action: {t}" for t in task_lines[:3]]
        ) or [f"Captured {len(segments)} utterances across {len(recap_data.get('speaker_talk_time') or [])} speakers."]

        slack_parts = ["*CallRizer recap*"]
        if decision_lines:
            slack_parts.append("\n*Decisions*\n" + "\n".join(f"• {d}" for d in decision_lines))
        if task_lines:
            slack_parts.append("\n*Action items*\n" + "\n".join(f"☐ {t}" for t in task_lines))
        if open_q_lines:
            slack_parts.append("\n*Open questions*\n" + "\n".join(f"• {q}" for q in open_q_lines))

        email_body = "\n\n".join(
            [
                "Hi team,",
                "Here is a quick recap from our call:",
                *(["Decisions:\n" + "\n".join(f"- {d}" for d in decision_lines)] if decision_lines else []),
                *(["Action items:\n" + "\n".join(f"- {t}" for t in task_lines)] if task_lines else []),
                *(["Open questions:\n" + "\n".join(f"- {q}" for q in open_q_lines)] if open_q_lines else []),
                f"Best,\n{user_name}",
            ]
        )
        def _plural(n: int, word: str) -> str:
            return f"{n} {word}{'' if n == 1 else 's'}"

        n_topics = len(recap_data.get("topics") or [])
        return {
            "engine": "local",
            "model": "instant-local",
            "latency_ms": 0.0,
            "headline": f"Session covered {_plural(n_topics, 'topic')}, {_plural(len(tasks), 'action item')}, and {_plural(len(decisions), 'decision')}.",
            "highlights": highlights,
            "risks": open_q_lines[:3],
            "slack_post": "\n".join(slack_parts),
            "email_subject": "Meeting recap & action items",
            "email_body": email_body,
        }

    def refine_utterance(
        self,
        text: str,
        speaker_name: str,
        user_name: str,
        recent_segments: List[TranscriptSegment],
    ) -> Dict[str, Any]:
        """Stage-2 LLM refinement to verify direct address, indirect requests, and compound clauses."""
        if not self._can_call_llm("enable_alert_refinement"):
            return {
                "engine": "local",
                "model": "disabled",
                "addresses_user": False,
                "reason": "Enable AI Copilot and alert refinement in Settings to run Stage-2 analysis.",
                "clean_task_title": None,
                "urgency": "normal",
            }
        transcript_text = _format_transcript(recent_segments[-5:], max_chars=2500)
        sys_prompt = (
            "Decide whether the latest utterance requires a direct response or action from the user. "
            "Handle compound clauses and indirect requests accurately, and ignore third-person mentions. "
            "Respond ONLY with valid JSON: "
            '{"addresses_user":true|false,"urgency":"critical|high|normal|ignore",'
            '"reason":"short explanation","clean_task_title":"string or null"}'
        )
        user_prompt = (
            f"User name: {user_name}\n"
            f"Speaker: {speaker_name}\n"
            f"Utterance: {text}\n"
            f"Prior context:\n{transcript_text}"
        )
        raw, latency_ms = self._chat(
            [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_prompt}],
            temperature=0.1,
            max_tokens=220,
            json_mode=True,
            reasoning_effort="low",
            timeout=15.0,
        )
        parsed = _parse_json_object(raw) or {}
        return {
            "engine": "llm",
            "model": self._config.model,
            "latency_ms": latency_ms,
            "addresses_user": bool(parsed.get("addresses_user", False)),
            "urgency": str(parsed.get("urgency") or "normal"),
            "reason": str(parsed.get("reason") or ""),
            "clean_task_title": parsed.get("clean_task_title"),
        }

    def transcribe_audio_bytes(
        self,
        filename: str,
        audio_bytes: bytes,
        language: Optional[str] = "en",
    ) -> Dict[str, Any]:
        """Transcribe an uploaded audio file via Groq/OpenAI /audio/transcriptions."""
        self._ensure_loaded()
        if not self._config.enabled or not self._config.enable_cloud_transcription:
            raise RuntimeError("Enable AI Copilot & Cloud transcription in Settings first.")
        model = self._config.transcription_model.strip()
        if not model:
            raise RuntimeError("Selected provider does not configure a cloud transcription model (use Groq or OpenAI).")
        key, _ = self._resolve_api_key()
        if not key and not self._is_key_optional():
            raise RuntimeError("Add your Groq or OpenAI API key in Settings → AI Copilot first.")

        url = f"{self._config.base_url.rstrip('/')}/audio/transcriptions"
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        data: Dict[str, str] = {"model": model, "response_format": "verbose_json"}
        if language:
            data["language"] = language

        start = time.perf_counter()
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(
                url,
                headers=headers,
                data=data,
                files={"file": (filename or "meeting.wav", audio_bytes, "application/octet-stream")},
            )
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 1)
        if resp.status_code >= 400:
            raise RuntimeError(f"Transcription returned HTTP {resp.status_code}: {resp.text[:240]}")
        payload = resp.json()
        with self._lock:
            self._total_requests += 1
            self._total_latency_ms += elapsed_ms
            self._last_error = None
        return {
            "model": model,
            "latency_ms": elapsed_ms,
            "text": payload.get("text", ""),
            "segments": payload.get("segments") or [],
            "duration": payload.get("duration") or 0.0,
        }


llm_service = LLMService()
