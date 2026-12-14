"""SQLAlchemy models owned by the telemetry vertical slice."""

from __future__ import annotations

import uuid
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import relationship
from app.database import Base


def generate_uuid() -> str:
    return str(uuid.uuid4())


new_id = generate_uuid


class TelemetryEvent(Base):
    __tablename__ = "telemetry_events"
    id = Column(String(36), primary_key=True, default=generate_uuid)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    trace_id = Column(String(32), nullable=False)
    span_id = Column(String(16), nullable=False)
    parent_span_id = Column(String(16), nullable=True)
    request_id = Column(String(36), nullable=True)
    session_id = Column(String(36), nullable=True)
    user_id = Column(String, nullable=True)
    kind = Column(String(32), nullable=False)
    level = Column(String(10), nullable=False)
    name = Column(String(200), nullable=False)
    message = Column(Text, nullable=True)
    duration_ms = Column(Float, nullable=True)
    status_code = Column(Integer, nullable=True)
    fingerprint = Column(String(64), nullable=True)
    attributes = Column(JSON, nullable=False, default=dict)
    environment = Column(String(80), nullable=False)
    release = Column(String(80), nullable=True)
    __table_args__ = (
        Index("ix_telemetry_created", "created_at", "id"),
        Index("ix_telemetry_trace", "trace_id", "created_at"),
        Index("ix_telemetry_session", "session_id", "created_at"),
        Index("ix_telemetry_user", "user_id", "created_at"),
        Index("ix_telemetry_kind", "kind", "created_at"),
        Index("ix_telemetry_errors", "level", "fingerprint", "created_at"),
        Index("ix_telemetry_request", "request_id"),
    )


class FeedbackSubmission(Base):
    """A durable copy of in-app feedback, mirrored to a private project board.

    Telemetry events are pruned by age and volume; product feedback must not be,
    so the submission is stored here in the same transaction as its telemetry row.
    """

    __tablename__ = "feedback_submissions"
    id = Column(String(36), primary_key=True, default=generate_uuid)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    event_id = Column(String(36), unique=True)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"))
    category = Column(String(16), nullable=False, server_default="bug")
    page = Column(String(500))
    message = Column(Text, nullable=False)
    trace_id = Column(String(32))
    status = Column(String(16), nullable=False, server_default="pending")
    attempts = Column(Integer, nullable=False, server_default="0")
    next_attempt_at = Column(DateTime(timezone=True))
    last_error = Column(Text)
    ticket_id = Column(String(64))
    sent_at = Column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("status IN ('pending','sent','failed')", name="ck_feedback_status"),
        Index("ix_feedback_submissions_pending", "status", "next_attempt_at"),
    )
