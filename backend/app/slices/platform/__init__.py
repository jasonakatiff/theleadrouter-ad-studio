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

_MODULE_EXPORTS: dict[str, set[str]] = {
    "settings_route": {"SettingsRoute", "platform_failure"},
    "service": {
        "query_workspace_accounts_rls",
        "query_workspace_audit_events_rls",
    },
    "auth_routes": {
        "register",
        "login",
        "login_json",
        "refresh_token",
        "logout",
        "get_current_user_info",
        "update_current_user",
    },
    "users_routes": {
        "list_users",
        "get_user",
        "update_user",
        "delete_user",
        "update_user_roles",
        "list_roles",
        "create_role",
        "delete_role",
        "update_role_permissions",
        "list_permissions",
        "create_permission",
    },
    "api_keys_routes": {
        "MAX_ACTIVE_KEYS",
        "KeyName",
        "KeyCreate",
        "KeyMetadata",
        "KeyResult",
        "KeyCreated",
        "KeyList",
        "iso",
        "public_key",
        "owned_key",
        "list_keys",
        "create_key",
        "rename_key",
        "revoke_key",
    },
    "themes_routes": {
        "MAX_THEME_BYTES",
        "MAX_THEMES",
        "COLOR",
        "luminance",
        "contrast",
        "Palette",
        "ThemeDocument",
        "ThemeRecord",
        "ThemeResult",
        "ThemeList",
        "GitHubImport",
        "fetch_theme",
        "list_themes",
        "create_theme",
        "import_github",
        "update_theme",
        "refresh_github",
        "delete_theme",
    },
    "help_routes": {
        "DOCS",
        "available_docs",
        "list_docs",
        "read_doc",
        "endpoint_index",
        "download_bundle",
    },
    "installation_routes": {
        "can_manage",
        "installation_admin",
        "ProviderKey",
        "SetupProgress",
        "read_installation",
        "update_progress",
        "list_providers",
        "save_key",
        "disconnect",
        "test_connection",
    },
    "workspaces_routes": {
        "StrictRequest",
        "WorkspaceRequest",
        "MemberRequest",
        "GrantRequest",
        "ConnectionRequest",
        "SyncRequest",
        "workspace_payload",
        "person_payload",
        "connection_payload",
        "personal_connections",
        "create_workspace",
        "list_workspaces",
        "list_members",
        "member_candidates",
        "managed_connections",
        "list_account_grants",
        "put_member",
        "put_account_grant",
        "register_connection",
        "list_connections",
        "reconnect_account",
        "list_audit",
        "request_sync",
        "account_snapshot",
        "sync_job",
    },
}

_ROUTER_MODULES: dict[str, str] = {
    "auth_router": "auth_routes",
    "users_router": "users_routes",
    "api_keys_router": "api_keys_routes",
    "themes_router": "themes_routes",
    "help_router": "help_routes",
    "installation_router": "installation_routes",
    "workspaces_router": "workspaces_routes",
}

_ALIASED_EXPORTS: dict[str, str] = {
    "theme_payload": "themes_routes.payload",
    "owned_theme": "themes_routes.owned",
    "save_new_theme": "themes_routes.save_new",
    "workspace_page": "workspaces_routes.page",
}

_DIRECT_LOOKUP: dict[str, str] = {
    attr_name: module_name
    for module_name, attrs in _MODULE_EXPORTS.items()
    for attr_name in attrs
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
    *_DIRECT_LOOKUP.keys(),
    *_ROUTER_MODULES.keys(),
    *_ALIASED_EXPORTS.keys(),
]


def __getattr__(name: str):
    if name in _DIRECT_LOOKUP:
        module_name, attr_name = _DIRECT_LOOKUP[name], name
    elif name in _ROUTER_MODULES:
        module_name, attr_name = _ROUTER_MODULES[name], "router"
    elif name in _ALIASED_EXPORTS:
        module_name, attr_name = _ALIASED_EXPORTS[name].split(".", 1)
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod = import_module(f".{module_name}", __name__)
    value = getattr(mod, attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
