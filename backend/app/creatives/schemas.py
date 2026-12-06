from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, model_validator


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
    metadata: CreativeMetadata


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
