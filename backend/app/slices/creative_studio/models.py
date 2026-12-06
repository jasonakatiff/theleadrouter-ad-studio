"""SQLAlchemy models owned by the creative_studio vertical slice."""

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
    event,
    func,
    text,
)
from sqlalchemy.orm import relationship
from app.database import Base


def _ensure_rls_after_create(_target, connection, **kw) -> None:
    if connection.dialect.name == "postgresql" and not kw.get("tables"):
        from app.slices.rls import ensure_rls_foundation

        ensure_rls_foundation(connection)


if not getattr(Base.metadata, "_adstudio_rls_listener_attached", False):
    event.listen(Base.metadata, "after_create", _ensure_rls_after_create)
    setattr(Base.metadata, "_adstudio_rls_listener_attached", True)


def generate_uuid() -> str:
    return str(uuid.uuid4())


new_id = generate_uuid


class WinningAd(Base):
    __tablename__ = "winning_ads"
    workspace_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)

    id = Column(String, primary_key=True, default=generate_uuid)
    name = Column(String, nullable=False)
    image_url = Column(String, nullable=False)
    notes = Column(Text, nullable=True)
    tags = Column(Text, nullable=True)
    analysis = Column(Text, nullable=True)
    recreation_prompt = Column(Text, nullable=True)
    topic = Column(String, nullable=True)
    mood = Column(String, nullable=True)
    subject_matter = Column(String, nullable=True)
    copy_analysis = Column(Text, nullable=True)
    product_name = Column(String, nullable=True)
    category = Column(String, nullable=True)
    design_style = Column(String, nullable=True)
    filename = Column(String, nullable=True)
    structural_analysis = Column(Text, nullable=True)
    layering = Column(Text, nullable=True)
    template_structure = Column(JSON, nullable=True)
    color_palette = Column(JSON, nullable=True)
    typography_system = Column(JSON, nullable=True)
    copy_patterns = Column(JSON, nullable=True)
    visual_elements = Column(JSON, nullable=True)
    template_category = Column(String, nullable=True)

    # Ad Remix Engine fields
    blueprint_json = Column(JSON, nullable=True)  # Stores the deconstructed blueprint
    blueprint_analyzed_at = Column(DateTime(timezone=True), nullable=True)  # When blueprint was created

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    generated_ads = relationship("GeneratedAd", back_populates="template")


class GeneratedAd(Base):
    __tablename__ = "generated_ads"
    workspace_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)

    id = Column(String, primary_key=True, default=generate_uuid)
    generation_context = Column(JSON, nullable=True)
    created_by_id = Column(String, ForeignKey("users.id", ondelete="SET NULL"))
    brand_id = Column(String, nullable=True)
    product_id = Column(String, nullable=True) # Assuming product_id is also FK, though not explicit in original schema it makes sense
    template_id = Column(String, ForeignKey("winning_ads.id", ondelete="SET NULL"), nullable=True)
    image_url = Column(String, nullable=True)  # Changed to nullable for video ads
    headline = Column(String, nullable=True)
    body = Column(Text, nullable=True)
    cta = Column(String, nullable=True)
    size_name = Column(String, nullable=True)
    dimensions = Column(String, nullable=True)
    prompt = Column(Text, nullable=True)
    ad_bundle_id = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    # Video support fields
    media_type = Column(String, default='image')  # 'image' or 'video'
    video_url = Column(String, nullable=True)
    video_id = Column(String, nullable=True)  # Facebook video ID
    thumbnail_url = Column(String, nullable=True)

    template = relationship("WinningAd", back_populates="generated_ads")


class Prompt(Base):
    __tablename__ = "prompts"
    workspace_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)

    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    category = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    variables = Column(JSON, nullable=True)  # List of variable names
    template = Column(Text, nullable=False)  # The actual prompt template
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


class AdStyle(Base):
    __tablename__ = "ad_styles"
    workspace_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)

    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    category = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    best_for = Column(JSON, nullable=True)  # List of industries
    visual_layout = Column(String, nullable=True)
    psychology = Column(Text, nullable=True)
    mood = Column(String, nullable=True)
    lighting = Column(String, nullable=True)
    composition = Column(String, nullable=True)
    design_style = Column(String, nullable=True)
    prompt = Column(Text, nullable=True)  # Image generation prompt
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


class CreativeAsset(Base):
    __tablename__ = "creative_assets"
    workspace_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)
    id = Column(String, primary_key=True, default=generate_uuid)
    generated_ad_id = Column(
        String, ForeignKey("generated_ads.id", ondelete="SET NULL"), unique=True
    )
    source_type = Column(String(32), nullable=False)
    created_by_id = Column(
        String, ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    registered_by_id = Column(String, ForeignKey("users.id", ondelete="SET NULL"))
    name = Column(String(255), nullable=False)
    media_url = Column(Text, nullable=False)
    media_type = Column(String(10), nullable=False)
    thumbnail_url = Column(Text)
    generation_context = Column(JSON, nullable=False, default=dict, server_default="{}")
    metadata_values = Column(JSON, nullable=False, default=dict, server_default="{}")
    metadata_revision = Column(Integer, nullable=False, default=0, server_default="0")
    analysis_status = Column(
        String(20), nullable=False, default="pending", server_default="pending"
    )
    analysis_error = Column(Text)
    analysis_model = Column(String(100))
    analyzed_by_id = Column(String, ForeignKey("users.id", ondelete="SET NULL"))
    analyzed_at = Column(DateTime(timezone=True))
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    archived_at = Column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint(
            "source_type IN ('system_generated','external_upload')",
            name="ck_creative_source",
        ),
        CheckConstraint("media_type IN ('image','video')", name="ck_creative_media"),
        CheckConstraint(
            "analysis_status IN ('pending','ready','failed')",
            name="ck_creative_analysis",
        ),
    )


class CreativeEvent(Base):
    __tablename__ = "creative_events"
    workspace_id = Column(String(64), nullable=False, default="default", server_default="default", index=True)
    id = Column(String, primary_key=True, default=generate_uuid)
    asset_id = Column(
        String, ForeignKey("creative_assets.id"), nullable=False, index=True
    )
    actor_id = Column(String, ForeignKey("users.id", ondelete="SET NULL"))
    action = Column(String(32), nullable=False)
    details = Column(JSON, nullable=False, default=dict)
    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
