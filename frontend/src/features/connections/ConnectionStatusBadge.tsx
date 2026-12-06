import { StatusBadge } from '@adstudio/ui';
import type { ConnectionHealthState } from './types';

export interface ConnectionStatusBadgeProps {
  state: ConnectionHealthState;
  className?: string;
}

const STATE_TO_BADGE: Record<
  ConnectionHealthState,
  { status: string; label: string }
> = {
  connected: { status: 'connected', label: 'Connected' },
  disconnected: { status: 'disconnected', label: 'Disconnected' },
  expired: { status: 'expired', label: 'Token expired' },
  selection_required: { status: 'pending', label: 'Select account' },
  unavailable: { status: 'temporarily_unavailable', label: 'Unavailable' },
};

export function ConnectionStatusBadge({
  state,
  className,
}: ConnectionStatusBadgeProps) {
  const mapped = STATE_TO_BADGE[state];
  return (
    <StatusBadge
      status={mapped.status}
      label={mapped.label}
      className={className}
    />
  );
}
