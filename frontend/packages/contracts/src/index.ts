export type ApiErrorCode = string;

export interface ApiErrorDetail {
  code: ApiErrorCode;
  message: string;
  details: Record<string, unknown> | null;
}

export interface ApiErrorEnvelope {
  error: ApiErrorDetail;
}

export interface PaginationMeta {
  total: number;
  limit: number;
  offset: number;
  hasMore: boolean;
}

export interface PaginatedResponse<T> {
  data: T[];
  pagination: PaginationMeta;
}

export class InvalidStateTransitionError extends Error {
  readonly machine: string;
  readonly from: string;
  readonly to: string;

  constructor(machine: string, from: string, to: string) {
    super(`Invalid ${machine} state transition from "${from}" to "${to}".`);
    this.name = 'InvalidStateTransitionError';
    this.machine = machine;
    this.from = from;
    this.to = to;
    Object.setPrototypeOf(this, InvalidStateTransitionError.prototype);
  }
}

export interface StateMachine<S extends string> {
  readonly name: string;
  readonly states: readonly S[];
  readonly transitions: Readonly<Record<S, readonly S[]>>;
  canTransition(from: S, to: S): boolean;
  assertTransition(from: S, to: S): void;
}

export function defineStateMachine<S extends string>(
  name: string,
  transitions: Record<S, readonly NoInfer<S>[]>,
): StateMachine<S> {
  const states = Object.freeze(Object.keys(transitions) as S[]);
  const frozenEntries = states.map(
    (state) => [state, Object.freeze(Array.from(transitions[state]))] as const,
  );
  const frozenTransitions = Object.freeze(
    Object.fromEntries(frozenEntries) as Record<S, readonly S[]>,
  );

  const canTransition = (from: S, to: S): boolean => {
    if (
      !Object.prototype.hasOwnProperty.call(frozenTransitions, from) ||
      !Object.prototype.hasOwnProperty.call(frozenTransitions, to)
    ) {
      return false;
    }
    return frozenTransitions[from].includes(to);
  };

  const assertTransition = (from: S, to: S): void => {
    if (!canTransition(from, to)) {
      throw new InvalidStateTransitionError(name, String(from), String(to));
    }
  };

  return Object.freeze({
    name,
    states,
    transitions: frozenTransitions,
    canTransition,
    assertTransition,
  });
}

export type DeliveryJobStatus =
  | 'queued'
  | 'working'
  | 'succeeded'
  | 'failed'
  | 'needs_reconciliation'
  | 'cancelled';

export const DELIVERY_JOB_MACHINE: StateMachine<DeliveryJobStatus> =
  defineStateMachine<DeliveryJobStatus>('delivery_job', {
    queued: ['working', 'failed', 'cancelled'],
    working: ['queued', 'succeeded', 'failed', 'needs_reconciliation'],
    succeeded: [],
    failed: ['queued'],
    needs_reconciliation: ['succeeded'],
    cancelled: [],
  });

export type PluginRunStatus =
  | 'queued'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'cancelled'
  | 'expired';

export const PLUGIN_RUN_MACHINE: StateMachine<PluginRunStatus> =
  defineStateMachine<PluginRunStatus>('plugin_run', {
    queued: ['running', 'cancelled', 'expired'],
    running: ['succeeded', 'failed', 'cancelled', 'expired'],
    succeeded: [],
    failed: [],
    cancelled: [],
    expired: [],
  });

export type InstallationSetupStatus =
  | 'pending'
  | 'in_progress'
  | 'deferred'
  | 'complete';

export const INSTALLATION_SETUP_MACHINE: StateMachine<InstallationSetupStatus> =
  defineStateMachine<InstallationSetupStatus>('installation_setup', {
    pending: ['in_progress', 'deferred', 'complete'],
    in_progress: ['deferred', 'complete'],
    deferred: ['in_progress', 'complete'],
    complete: [],
  });

const MAX_CURRENCY_DECIMALS = 12;
const MAX_SAFE_BIGINT = BigInt(Number.MAX_SAFE_INTEGER);

function assertValidDecimals(decimals: number): void {
  if (
    !Number.isSafeInteger(decimals) ||
    decimals < 0 ||
    decimals > MAX_CURRENCY_DECIMALS
  ) {
    throw new RangeError(
      `Currency decimals must be an integer between 0 and ${MAX_CURRENCY_DECIMALS}.`,
    );
  }
}

export function formatMinorUnits(minor: number, decimals = 2): string {
  assertValidDecimals(decimals);
  if (!Number.isSafeInteger(minor)) {
    throw new RangeError('Minor unit amount must be a safe integer.');
  }

  const raw = BigInt(minor);
  if (raw === 0n) {
    return decimals === 0 ? '0' : `0.${'0'.repeat(decimals)}`;
  }

  const sign = raw < 0n ? '-' : '';
  const magnitude = raw < 0n ? -raw : raw;

  if (decimals === 0) {
    return `${sign}${magnitude.toString()}`;
  }

  const scale = 10n ** BigInt(decimals);
  const whole = magnitude / scale;
  const fraction = (magnitude % scale).toString().padStart(decimals, '0');
  return `${sign}${whole.toString()}.${fraction}`;
}

export function parseMajorToMinor(input: string, decimals = 2): number {
  assertValidDecimals(decimals);
  if (typeof input !== 'string') {
    throw new TypeError('Major unit amount must be a decimal string.');
  }

  const text = input.trim();
  if (text.length === 0) {
    throw new RangeError('Major unit amount must not be empty.');
  }

  const isNegative = text.startsWith('-');
  const unsigned = isNegative ? text.slice(1) : text;
  if (unsigned.length === 0 || !/^\d+(?:\.\d+)?$/.test(unsigned)) {
    throw new RangeError('Major unit amount must be a valid decimal string.');
  }

  const parts = unsigned.split('.');
  const wholePart = parts[0] ?? '0';
  const fractionPart = parts[1] ?? '';

  if (decimals === 0 && parts.length > 1) {
    throw new RangeError('Fractional digits are not permitted when decimals is 0.');
  }
  if (fractionPart.length > decimals) {
    throw new RangeError(
      `Major unit amount exceeds maximum precision of ${decimals} decimal places.`,
    );
  }

  const scale = 10n ** BigInt(decimals);
  const paddedFraction =
    decimals === 0 ? 0n : BigInt(fractionPart.padEnd(decimals, '0'));
  const magnitude = BigInt(wholePart) * scale + paddedFraction;

  if (magnitude > MAX_SAFE_BIGINT) {
    throw new RangeError('Minor unit amount exceeds safe integer bounds.');
  }
  if (magnitude === 0n) {
    return 0;
  }

  const signed = isNegative ? -magnitude : magnitude;
  return Number(signed);
}
