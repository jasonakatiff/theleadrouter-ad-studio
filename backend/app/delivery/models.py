# @moved-to backend/app/slices/delivery/models.py
"""Compatibility barrel re-exporting delivery slice models."""

from app.slices.delivery import DeliverySettings, DeliveryJob, DeliveryMutation, ManagedAd, DeliverySync, AdInsight, ApiRequest, ApiCooldown, ProviderCache, StagedInsight, DeliveryPostAttempt, DeliveryNotification, generate_uuid, new_id

__all__ = ["DeliverySettings", "DeliveryJob", "DeliveryMutation", "ManagedAd", "DeliverySync", "AdInsight", "ApiRequest", "ApiCooldown", "ProviderCache", "StagedInsight", "DeliveryPostAttempt", "DeliveryNotification", "generate_uuid", "new_id"]
