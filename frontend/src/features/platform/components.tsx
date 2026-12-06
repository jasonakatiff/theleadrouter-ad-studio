import { StatusBadge } from '@adstudio/ui';
import type {
  ApiKeyRecord,
  InstallationStatusPayload,
  WorkspaceConnection,
} from './types';

export interface WorkspaceConnectionsListProps {
  connections: readonly WorkspaceConnection[];
}

export function WorkspaceConnectionsList({
  connections,
}: WorkspaceConnectionsListProps) {
  if (connections.length === 0) {
    return (
      <p className="text-sm text-muted">
        No workspace ad accounts are shared with your account yet.
      </p>
    );
  }

  return (
    <ul className="divide-y divide-line border border-line rounded-xl bg-panel">
      {connections.map((conn) => (
        <li
          key={conn.id}
          className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-sm"
        >
          <div>
            <p className="font-medium text-foreground">
              {conn.account_name ?? conn.external_account_id}
            </p>
            <p className="text-xs text-muted">
              {conn.provider.toUpperCase()} · {conn.external_account_id}
              {conn.can_sync ? ' · Sync enabled' : ' · Read only'}
            </p>
          </div>
          <StatusBadge
            status={conn.state === 'connected' ? 'connected' : 'disconnected'}
            label={conn.state === 'connected' ? 'Connected' : 'Unavailable'}
          />
        </li>
      ))}
    </ul>
  );
}

export function deriveApiKeyStatus(key: ApiKeyRecord, nowMs = Date.now()): string {
  if (key.revokedAt) {
    return 'revoked';
  }
  if (key.expiresAt && Date.parse(key.expiresAt) <= nowMs) {
    return 'expired';
  }
  return 'active';
}

export interface ApiKeyTableProps {
  keys: readonly ApiKeyRecord[];
  onRevoke?: (keyId: string) => void;
}

export function ApiKeyTable({ keys, onRevoke }: ApiKeyTableProps) {
  if (keys.length === 0) {
    return <p className="text-sm text-muted">No personal API keys issued.</p>;
  }

  return (
    <div className="overflow-x-auto border border-line rounded-xl bg-panel">
      <table className="w-full text-left text-sm">
        <thead>
          <tr className="border-b border-line text-muted">
            <th className="px-4 py-3">Name</th>
            <th className="px-4 py-3">Prefix</th>
            <th className="px-4 py-3">Scopes</th>
            <th className="px-4 py-3">Status</th>
            {onRevoke && <th className="px-4 py-3">Actions</th>}
          </tr>
        </thead>
        <tbody>
          {keys.map((key) => {
            const keyStatus = deriveApiKeyStatus(key);
            return (
              <tr key={key.id} className="border-b border-line-soft last:border-b-0">
                <td className="px-4 py-3 font-medium text-foreground">{key.name}</td>
                <td className="px-4 py-3 font-mono text-xs text-secondary">
                  {key.prefix ?? '—'}
                </td>
                <td className="px-4 py-3 text-xs text-secondary">
                  {key.scopes.join(', ')}
                </td>
                <td className="px-4 py-3">
                  <StatusBadge status={keyStatus} />
                </td>
                {onRevoke && (
                  <td className="px-4 py-3">
                    {keyStatus === 'active' ? (
                      <button
                        type="button"
                        aria-label={`Revoke ${key.name}`}
                        onClick={() => onRevoke(key.id)}
                        className="px-3 py-1 text-xs font-medium text-red-600 bg-white border border-red-300 rounded-lg hover:bg-red-50"
                      >
                        Revoke
                      </button>
                    ) : (
                      <span className="text-xs text-muted">—</span>
                    )}
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export interface InstallationStatusCardProps {
  installation: InstallationStatusPayload;
}

export function InstallationStatusCard({ installation }: InstallationStatusCardProps) {
  return (
    <section
      aria-label="Installation status"
      className="border border-line rounded-xl bg-panel p-5 space-y-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-foreground">
            Installation setup ({installation.step})
          </h2>
          <p className="text-xs text-muted">
            {installation.setup_required
              ? 'Setup actions remain open for administrators.'
              : 'Workspace setup checks satisfied.'}
          </p>
        </div>
        <StatusBadge status={installation.status} />
      </div>
      <div className="flex flex-wrap gap-3 text-xs text-secondary">
        <span>
          Image generation:{' '}
          <strong>
            {installation.capabilities.image_generation ? 'Ready' : 'Not configured'}
          </strong>
        </span>
        <span>
          Copy generation:{' '}
          <strong>
            {installation.capabilities.copy_generation ? 'Ready' : 'Not configured'}
          </strong>
        </span>
      </div>
    </section>
  );
}
