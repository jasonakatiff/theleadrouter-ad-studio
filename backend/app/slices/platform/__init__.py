"""Public front door for the platform vertical slice."""

from importlib import import_module

from .models import (
    ApiKey,
    InstallationState,
    Permission,
    RefreshToken,
    Role,
    User,
    UserTheme,
    Workspace,
    WorkspaceAccount,
    WorkspaceAccountGrant,
    WorkspaceAuditEvent,
    WorkspaceMembership,
    generate_uuid,
    new_id,
    role_permissions,
    user_roles,
)

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "SettingsRoute": ("settings_route", "SettingsRoute"),
    "platform_failure": ("settings_route", "platform_failure"),
    "query_workspace_accounts_rls": ("service", "query_workspace_accounts_rls"),
    "query_workspace_audit_events_rls": ("service", "query_workspace_audit_events_rls"),
    # Auth router & handlers
    "auth_router": ("auth_routes", "router"),
    "register": ("auth_routes", "register"),
    "login": ("auth_routes", "login"),
    "login_json": ("auth_routes", "login_json"),
    "refresh_token": ("auth_routes", "refresh_token"),
    "logout": ("auth_routes", "logout"),
    "get_current_user_info": ("auth_routes", "get_current_user_info"),
    "update_current_user": ("auth_routes", "update_current_user"),
    # Users router & handlers
    "users_router": ("users_routes", "router"),
    "list_users": ("users_routes", "list_users"),
    "get_user": ("users_routes", "get_user"),
    "update_user": ("users_routes", "update_user"),
    "delete_user": ("users_routes", "delete_user"),
    "update_user_roles": ("users_routes", "update_user_roles"),
    "list_roles": ("users_routes", "list_roles"),
    "create_role": ("users_routes", "create_role"),
    "delete_role": ("users_routes", "delete_role"),
    "update_role_permissions": ("users_routes", "update_role_permissions"),
    "list_permissions": ("users_routes", "list_permissions"),
    "create_permission": ("users_routes", "create_permission"),
    # API keys router & schemas/helpers
    "api_keys_router": ("api_keys_routes", "router"),
    "MAX_ACTIVE_KEYS": ("api_keys_routes", "MAX_ACTIVE_KEYS"),
    "KeyName": ("api_keys_routes", "KeyName"),
    "KeyCreate": ("api_keys_routes", "KeyCreate"),
    "KeyMetadata": ("api_keys_routes", "KeyMetadata"),
    "KeyResult": ("api_keys_routes", "KeyResult"),
    "KeyCreated": ("api_keys_routes", "KeyCreated"),
    "KeyList": ("api_keys_routes", "KeyList"),
    "iso": ("api_keys_routes", "iso"),
    "public_key": ("api_keys_routes", "public_key"),
    "owned_key": ("api_keys_routes", "owned_key"),
    "list_keys": ("api_keys_routes", "list_keys"),
    "create_key": ("api_keys_routes", "create_key"),
    "rename_key": ("api_keys_routes", "rename_key"),
    "revoke_key": ("api_keys_routes", "revoke_key"),
    # Themes router & schemas/helpers
    "themes_router": ("themes_routes", "router"),
    "MAX_THEME_BYTES": ("themes_routes", "MAX_THEME_BYTES"),
    "MAX_THEMES": ("themes_routes", "MAX_THEMES"),
    "COLOR": ("themes_routes", "COLOR"),
    "luminance": ("themes_routes", "luminance"),
    "contrast": ("themes_routes", "contrast"),
    "Palette": ("themes_routes", "Palette"),
    "ThemeDocument": ("themes_routes", "ThemeDocument"),
    "ThemeRecord": ("themes_routes", "ThemeRecord"),
    "ThemeResult": ("themes_routes", "ThemeResult"),
    "ThemeList": ("themes_routes", "ThemeList"),
    "GitHubImport": ("themes_routes", "GitHubImport"),
    "theme_payload": ("themes_routes", "payload"),
    "owned_theme": ("themes_routes", "owned"),
    "save_new_theme": ("themes_routes", "save_new"),
    "fetch_theme": ("themes_routes", "fetch_theme"),
    "list_themes": ("themes_routes", "list_themes"),
    "create_theme": ("themes_routes", "create_theme"),
    "import_github": ("themes_routes", "import_github"),
    "update_theme": ("themes_routes", "update_theme"),
    "refresh_github": ("themes_routes", "refresh_github"),
    "delete_theme": ("themes_routes", "delete_theme"),
    # Help router & helpers
    "help_router": ("help_routes", "router"),
    "DOCS": ("help_routes", "DOCS"),
    "available_docs": ("help_routes", "available_docs"),
    "list_docs": ("help_routes", "list_docs"),
    "read_doc": ("help_routes", "read_doc"),
    "endpoint_index": ("help_routes", "endpoint_index"),
    "download_bundle": ("help_routes", "download_bundle"),
    # Installation router & helpers
    "installation_router": ("installation_routes", "router"),
    "can_manage": ("installation_routes", "can_manage"),
    "installation_admin": ("installation_routes", "installation_admin"),
    "ProviderKey": ("installation_routes", "ProviderKey"),
    "SetupProgress": ("installation_routes", "SetupProgress"),
    "read_installation": ("installation_routes", "read_installation"),
    "update_progress": ("installation_routes", "update_progress"),
    "list_providers": ("installation_routes", "list_providers"),
    "save_key": ("installation_routes", "save_key"),
    "disconnect": ("installation_routes", "disconnect"),
    "test_connection": ("installation_routes", "test_connection"),
    # Workspaces router & helpers
    "workspaces_router": ("workspaces_routes", "router"),
    "StrictRequest": ("workspaces_routes", "StrictRequest"),
    "WorkspaceRequest": ("workspaces_routes", "WorkspaceRequest"),
    "MemberRequest": ("workspaces_routes", "MemberRequest"),
    "GrantRequest": ("workspaces_routes", "GrantRequest"),
    "ConnectionRequest": ("workspaces_routes", "ConnectionRequest"),
    "SyncRequest": ("workspaces_routes", "SyncRequest"),
    "workspace_page": ("workspaces_routes", "page"),
    "workspace_payload": ("workspaces_routes", "workspace_payload"),
    "person_payload": ("workspaces_routes", "person_payload"),
    "connection_payload": ("workspaces_routes", "connection_payload"),
    "personal_connections": ("workspaces_routes", "personal_connections"),
    "create_workspace": ("workspaces_routes", "create_workspace"),
    "list_workspaces": ("workspaces_routes", "list_workspaces"),
    "list_members": ("workspaces_routes", "list_members"),
    "member_candidates": ("workspaces_routes", "member_candidates"),
    "managed_connections": ("workspaces_routes", "managed_connections"),
    "list_account_grants": ("workspaces_routes", "list_account_grants"),
    "put_member": ("workspaces_routes", "put_member"),
    "put_account_grant": ("workspaces_routes", "put_account_grant"),
    "register_connection": ("workspaces_routes", "register_connection"),
    "list_connections": ("workspaces_routes", "list_connections"),
    "reconnect_account": ("workspaces_routes", "reconnect_account"),
    "list_audit": ("workspaces_routes", "list_audit"),
    "request_sync": ("workspaces_routes", "request_sync"),
    "account_snapshot": ("workspaces_routes", "account_snapshot"),
    "sync_job": ("workspaces_routes", "sync_job"),
}

__all__ = [
    "user_roles",
    "role_permissions",
    "User",
    "Role",
    "Permission",
    "RefreshToken",
    "ApiKey",
    "Workspace",
    "WorkspaceMembership",
    "WorkspaceAccount",
    "WorkspaceAccountGrant",
    "WorkspaceAuditEvent",
    "UserTheme",
    "InstallationState",
    "generate_uuid",
    "new_id",
    *_LAZY_EXPORTS.keys(),
]


def __getattr__(name: str):
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    mod = import_module(f".{module_name}", __name__)
    value = getattr(mod, attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
