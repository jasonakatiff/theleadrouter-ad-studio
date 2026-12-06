# @moved-to backend/app/slices/creative_studio/models.py
"""Compatibility barrel re-exporting creative_studio slice models."""

from app.slices.creative_studio import CreativeAsset, CreativeEvent, generate_uuid, new_id

__all__ = ["CreativeAsset", "CreativeEvent", "generate_uuid", "new_id"]
