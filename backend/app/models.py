# @moved-to backend/app/slices/*/models.py
"""Compatibility barrel re-exporting slice-owned SQLAlchemy models."""

from app.database import Base
from app.slices.platform import generate_uuid
import app.slices.analytics  # noqa: F401
import app.slices.creative_studio  # noqa: F401
import app.slices.delivery  # noqa: F401
from app.slices.catalog import Brand, CustomerProfile, Product, brand_profiles
from app.slices.connections import AccountSnapshot, AccountSyncJob, GoogleAdsConnection, LeadRouterConnection, LeadRouterDefault, MetaAdsConnection, ProviderConnection, TikTokAdsConnection
from app.slices.creative_studio import AdStyle, GeneratedAd, Prompt, WinningAd
from app.slices.delivery import CampaignPreference, CampaignPreset, FacebookAd, FacebookAdSet, FacebookCampaign
from app.slices.platform import ApiKey, InstallationState, Permission, RefreshToken, Role, User, UserTheme, Workspace, WorkspaceAccount, WorkspaceAccountGrant, WorkspaceAuditEvent, WorkspaceMembership, role_permissions, user_roles
from app.slices.plugins import PluginInstallation, PluginRun
from app.slices.research import ApiUsageLog, BrandScrape, BrandScrapedAd, FacebookPage, KeywordBlacklist, PageBlacklist, SavedSearch, ScrapedAd, SearchLog, Vertical
from app.slices.telemetry import FeedbackSubmission, TelemetryEvent

__all__ = ["Base", "generate_uuid", "Brand", "CustomerProfile", "Product", "brand_profiles", "AccountSnapshot", "AccountSyncJob", "GoogleAdsConnection", "LeadRouterConnection", "LeadRouterDefault", "MetaAdsConnection", "ProviderConnection", "TikTokAdsConnection", "AdStyle", "GeneratedAd", "Prompt", "WinningAd", "CampaignPreference", "CampaignPreset", "FacebookAd", "FacebookAdSet", "FacebookCampaign", "ApiKey", "InstallationState", "Permission", "RefreshToken", "Role", "User", "UserTheme", "Workspace", "WorkspaceAccount", "WorkspaceAccountGrant", "WorkspaceAuditEvent", "WorkspaceMembership", "role_permissions", "user_roles", "PluginInstallation", "PluginRun", "ApiUsageLog", "BrandScrape", "BrandScrapedAd", "FacebookPage", "KeywordBlacklist", "PageBlacklist", "SavedSearch", "ScrapedAd", "SearchLog", "Vertical", "FeedbackSubmission", "TelemetryEvent"]
