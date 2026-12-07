import type { ApiErrorCode } from '@adstudio/contracts';

export class ApiRequestError extends Error {
  readonly status: number;
  readonly code: ApiErrorCode;
  readonly details: Record<string, unknown> | null;

  constructor(
    message: string,
    status: number,
    code: ApiErrorCode = `HTTP_${status}`,
    details: Record<string, unknown> | null = null,
  ) {
    super(message);
    this.name = 'ApiRequestError';
    this.status = status;
    this.code = code;
    this.details = details;
    Object.setPrototypeOf(this, ApiRequestError.prototype);
  }
}

function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

async function readErrorPayload(response: Response): Promise<unknown> {
  const contentType = response.headers?.get?.('content-type') ?? '';
  if (contentType.toLowerCase().includes('text/html')) {
    if (typeof response.text === 'function') {
      await response.text().catch(() => '');
    }
    return null;
  }

  if (typeof response.text === 'function') {
    const raw = await response.text().catch(() => '');
    const trimmed = raw.trim();
    if (trimmed.length === 0) {
      return null;
    }
    try {
      return JSON.parse(trimmed) as unknown;
    } catch {
      return null;
    }
  }

  if (typeof response.json === 'function') {
    try {
      return (await response.json()) as unknown;
    } catch {
      return null;
    }
  }

  return null;
}

function buildApiError(status: number, payload: unknown): ApiRequestError {
  const fallbackMessage = `Request failed (${status})`;
  const fallbackCode: ApiErrorCode = `HTTP_${status}`;

  if (!isPlainRecord(payload)) {
    return new ApiRequestError(fallbackMessage, status, fallbackCode, null);
  }

  const envelopeError = payload.error;
  if (isPlainRecord(envelopeError)) {
    const message =
      typeof envelopeError.message === 'string' && envelopeError.message.trim().length > 0
        ? envelopeError.message
        : fallbackMessage;
    const code =
      typeof envelopeError.code === 'string' && envelopeError.code.trim().length > 0
        ? envelopeError.code
        : fallbackCode;
    const details = isPlainRecord(envelopeError.details) ? envelopeError.details : null;
    return new ApiRequestError(message, status, code, details);
  }

  const legacyDetail = payload.detail;
  const detailMessage =
    typeof legacyDetail === 'string' && legacyDetail.trim().length > 0
      ? legacyDetail
      : fallbackMessage;
  const code =
    typeof payload.code === 'string' && payload.code.trim().length > 0
      ? payload.code
      : fallbackCode;
  const details = isPlainRecord(payload.details) ? payload.details : null;

  return new ApiRequestError(detailMessage, status, code, details);
}

export async function apiFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);

  if (!response.ok) {
    const errorPayload = await readErrorPayload(response);
    throw buildApiError(response.status, errorPayload);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const contentType = response.headers?.get?.('content-type') ?? '';
  if (contentType.toLowerCase().includes('text/html')) {
    throw new ApiRequestError(
      `Unexpected HTML response (${response.status})`,
      response.status,
      'INVALID_RESPONSE_CONTENT_TYPE',
      null,
    );
  }

  return (await response.json()) as T;
}
