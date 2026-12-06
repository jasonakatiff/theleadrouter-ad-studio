import type { PluginRunStatus } from '@adstudio/contracts';
import { StatusBadge } from '@adstudio/ui';

export interface PluginRunStatusBadgeProps {
  status: PluginRunStatus;
  className?: string;
}

export function PluginRunStatusBadge({
  status,
  className,
}: PluginRunStatusBadgeProps) {
  return <StatusBadge status={status} className={className} />;
}

export interface PluginEnabledBadgeProps {
  enabled: boolean;
  className?: string;
}

export function PluginEnabledBadge({
  enabled,
  className,
}: PluginEnabledBadgeProps) {
  return (
    <StatusBadge
      status={enabled ? 'enabled' : 'disabled'}
      label={enabled ? 'Enabled' : 'Disabled'}
      className={className}
    />
  );
}
