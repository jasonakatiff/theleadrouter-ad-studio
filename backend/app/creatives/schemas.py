import re
from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CUSTOM_TAG_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
MAX_CUSTOM_TAGS = 32


def validate_custom_tags(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        raise ValueError("custom_tags must be a JSON object mapping string keys to string values")
    if len(value) > MAX_CUSTOM_TAGS:
        raise ValueError(f"custom_tags supports at most {MAX_CUSTOM_TAGS} keys")
    cleaned: dict[str, str] = {}
    for key, raw_val in value.items():
        if not isinstance(key, str) or not CUSTOM_TAG_KEY_RE.fullmatch(key):
            raise ValueError(
                f"Invalid custom_tags key {key!r}: must match ^[a-z][a-z0-9_]{{0,63}}$"
            )
        if not isinstance(raw_val, str):
            raise ValueError(f"custom_tags[{key!r}] must be a string")
        trimmed = raw_val.strip()
        if not trimmed or len(trimmed) > 200:
            raise ValueError(
                f"custom_tags[{key!r}] must be 1..200 non-whitespace characters"
            )
        cleaned[key] = trimmed
    return cleaned


class CreativeMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")
    talent_type: Literal[
        "unknown",
        "none",
        "single_presenter",
        "multiple_presenters",
        "voiceover",
        "animated",
    ] = "unknown"
    talent_gender: Optional[Literal["male", "female", "mixed", "nonbinary"]] = None
    background: str = Field(default="unknown", min_length=1, max_length=300)
    camera_angle: str = Field(default="unknown", min_length=1, max_length=300)
    lighting: str = Field(default="unknown", min_length=1, max_length=300)
    composition: str = Field(default="unknown", min_length=1, max_length=300)
    color_scheme: str = Field(default="unknown", min_length=1, max_length=300)
    visual_style: str = Field(default="unknown", min_length=1, max_length=300)
    messaging_angle: str = Field(default="unknown", min_length=1, max_length=500)


class MetadataEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)
    metadata: Optional[CreativeMetadata] = None
    custom_tags: Optional[dict[str, Any]] = None
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)

    @field_validator("custom_tags")
    @classmethod
    def check_custom_tags(cls, value):
        if value is None:
            return None
        return validate_custom_tags(value)

    @field_validator("name")
    @classmethod
    def check_name(cls, value):
        if value is None:
            return None
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("name cannot be blank")
        return cleaned[:255]

    @model_validator(mode="after")
    def require_change(self):
        if self.metadata is None and self.custom_tags is None and self.name is None:
            raise ValueError("Provide metadata, custom_tags, or name to update")
        return self


class CreativeGroupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    creative_ids: list[str] = Field(min_length=2, max_length=200)
    group_count: Optional[int] = Field(default=None, ge=2, le=50)
    max_per_group: Optional[int] = Field(default=None, ge=1, le=200)
    base_name: str = Field(default="", max_length=120)

    @model_validator(mode="after")
    def validate_constraints(self):
        cleaned = [item.strip() for item in self.creative_ids if item and item.strip()]
        if len(cleaned) != len(self.creative_ids) or len(set(cleaned)) != len(cleaned):
            raise ValueError("creative_ids must contain distinct non-empty IDs")
        if self.group_count is not None and self.max_per_group is not None:
            raise ValueError("Provide either group_count or max_per_group, not both")
        self.creative_ids = cleaned
        self.base_name = " ".join(self.base_name.split())
        return self


class CreativeGroupSuggestion(BaseModel):
    label: str
    name: str
    rationale: str
    creative_ids: list[str]


class CreativeGroupResponse(BaseModel):
    groups: list[CreativeGroupSuggestion]
    model: str
