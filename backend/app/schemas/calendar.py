from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class CalendarConnectionCreate(BaseModel):
    provider_label: str = Field(..., min_length=1, max_length=100)
    ics_url: str = Field(..., min_length=8)
    visibility_mode: Literal["busy_only", "show_titles"] = "busy_only"


class CalendarConnectionUpdate(BaseModel):
    provider_label: Optional[str] = Field(None, min_length=1, max_length=100)
    ics_url: Optional[str] = Field(None, min_length=8)
    visibility_mode: Optional[Literal["busy_only", "show_titles"]] = None
    is_active: Optional[bool] = None


class CalendarConnectionResponse(BaseModel):
    id: UUID
    provider_label: str
    ics_url: Optional[str] = None
    visibility_mode: str
    is_active: bool
    last_synced_at: Optional[datetime] = None
    last_sync_error: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class CalendarConnectionListResponse(BaseModel):
    connections: List[CalendarConnectionResponse]


class CalendarFeedLinkResponse(BaseModel):
    feed_url: str


class ScheduleBlock(BaseModel):
    """One busy/scheduled block on a user's unified calendar."""

    id: str
    source: Literal["external", "meeting", "task", "event"]
    title: str
    start_at: datetime
    end_at: datetime
    is_all_day: bool = False
    status: Optional[str] = None
    is_masked: bool = False
    organizer_user_id: Optional[UUID] = None
    organizer_name: Optional[str] = None
    target_user_id: Optional[UUID] = None
    location: Optional[str] = None
    description: Optional[str] = None
    can_respond: bool = False


class ScheduleResponse(BaseModel):
    user_id: UUID
    user_name: str
    from_date: datetime
    to_date: datetime
    blocks: List[ScheduleBlock]


class MeetingCreateRequest(BaseModel):
    target_user_id: UUID
    title: str = Field(..., min_length=1, max_length=300)
    description: Optional[str] = None
    location: Optional[str] = None
    start_at: datetime
    end_at: datetime

    @model_validator(mode="after")
    def validate_times(self):
        if self.end_at <= self.start_at:
            raise ValueError("end_at must be after start_at")
        return self


class MeetingRespondRequest(BaseModel):
    status: Literal["approved", "discuss", "declined"]
    discuss_in_minutes: Optional[int] = Field(None, ge=5, le=480)
    response_note: Optional[str] = None


class MeetingResponse(BaseModel):
    id: UUID
    title: str
    description: Optional[str] = None
    location: Optional[str] = None
    start_at: datetime
    end_at: datetime
    organizer_user_id: UUID
    organizer_name: Optional[str] = None
    target_user_id: UUID
    target_name: Optional[str] = None
    status: str
    discuss_in_minutes: Optional[int] = None
    response_note: Optional[str] = None
    approval_request_id: Optional[UUID] = None
    resolved_at: Optional[datetime] = None
    created_at: datetime

    class Config:
        from_attributes = True


class MeetingListResponse(BaseModel):
    meetings: List[MeetingResponse]
