"""OpenAPI / JSON models using official spec §5 field names."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class _Extra(BaseModel):
    model_config = ConfigDict(extra="allow")


class ProjectOut(_Extra):
    id: str
    name: str
    created_at: str
    settings: Dict[str, Any] = Field(default_factory=dict)
    xai_token_usage_total: int = 0
    xai_cost_total: float = 0
    updated_at: Optional[str] = None
    deleted_at: Optional[str] = None


class SceneOut(_Extra):
    id: str
    project_id: str
    title: str
    order: int
    act_id: Optional[str] = None
    heading_raw: Optional[str] = None
    tempo: Optional[float] = Field(None, description="export tempo of the scene (None = project tempo)")


class CharacterOut(_Extra):
    id: str
    project_id: str
    name: str
    voice_profile: Dict[str, Any] = Field(default_factory=dict)
    default_instruct: Optional[str] = None
    aliases: Optional[List[str]] = None
    color: Optional[str] = None
    order: Optional[int] = None
    avatar_path: Optional[str] = None
    has_avatar: Optional[bool] = None
    avatar_source: Optional[str] = None
    avatar_url: Optional[str] = None


class LineOut(_Extra):
    id: str
    scene_id: str
    character_id: Optional[str] = None
    original_text: str
    marked_text: str
    params: Dict[str, Any] = Field(default_factory=dict)
    audio_path: Optional[str] = None
    status: str = Field("draft", description="draft | marked | queued | generating | ready | error | stale")
    seed: Optional[int] = None
    markup_source: str = Field("manual", description="manual | local | xai")
    line_type: Optional[str] = None
    order: Optional[int] = None
    tempo: Optional[float] = Field(None, description="export tempo of the line (None = scene/project tempo)")


class TrackClipOut(_Extra):
    id: str
    project_id: str
    track_id: str
    name: Optional[str] = None
    start_time: float = 0.0
    duration: Optional[float] = None
    volume: float = 1.0
    pan: float = 0.0
    fade_in_ms: int = 0
    fade_out_ms: int = 0
    line_id: Optional[str] = None
    audio_path: Optional[str] = None
    color: Optional[str] = None
    order: Optional[int] = None
    muted: bool = False
    meta: Dict[str, Any] = Field(default_factory=dict)


class TrackOut(_Extra):
    id: str
    project_id: str
    type: str = Field(..., description="voice | music | sfx; extensions: atmosphere, master")
    audio_path: Optional[str] = None
    volume: float = 1.0
    pan: float = 0.0
    start_time: float = 0.0
    name: Optional[str] = None
    character_id: Optional[str] = None
    end_time: Optional[float] = None
    fade_in: Optional[float] = None
    fade_out: Optional[float] = None
    order: Optional[int] = None
    muted: bool = False
    solo: bool = False
    color: Optional[str] = None
    clips: Optional[List[TrackClipOut]] = None


class MixOut(_Extra):
    id: str
    project_id: str
    master_volume: float = 1.0
    normalize_lufs: float = -16
    sample_rate: int = 24000
    format: str = Field("wav", description="wav | flac | mp3")
    ducking: bool = False
    ducking_db: float = -9
    updated_at: Optional[str] = None
    name: Optional[str] = None
    settings: Dict[str, Any] = Field(default_factory=dict)
    output_path: Optional[str] = None
    created_at: Optional[str] = None


class XAIRequestLogOut(_Extra):
    id: str
    project_id: str
    timestamp: str
    mode: str
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    total_tokens: Optional[int] = None  # pc-run-fixes-2 #6: incl. reasoning
    estimated_cost: Optional[float] = None
    actual_cost: Optional[float] = None
    status: str
