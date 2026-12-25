const EXTERNAL_PROTOCOLS = new Set(['http:', 'https:']);

/**
 * Validate an external URL for safe use in anchor hrefs.
 * Rejects javascript:, data:, vbscript:, file:, protocol-relative //, and malformed URLs.
 */
export function safeExternalUrl(value) {
    if (typeof value !== 'string') return null;
    const trimmed = value.trim();
    if (!trimmed || trimmed.startsWith('//')) return null;
    try {
        const parsed = new URL(trimmed);
        if (!EXTERNAL_PROTOCOLS.has(parsed.protocol)) return null;
        return parsed.href;
    } catch {
        return null;
    }
}

/**
 * Validate a download/media link URL: allows http(s):, blob:, or single-leading-slash relative paths.
 * Rejects javascript:, data:, vbscript:, file:, and protocol-relative // URLs.
 */
export function safeMediaHref(value) {
    if (typeof value !== 'string') return null;
    const trimmed = value.trim();
    if (!trimmed || trimmed.startsWith('//')) return null;
    if (trimmed.startsWith('/')) return trimmed;
    try {
        const parsed = new URL(trimmed);
        if (parsed.protocol === 'http:' || parsed.protocol === 'https:' || parsed.protocol === 'blob:') {
            return parsed.href;
        }
        return null;
    } catch {
        return null;
    }
}

/**
 * Validate an OAuth redirect URL before assigning window.location.href.
 * Requires https:// (or http://localhost / http://127.0.0.1 for local tests).
 */
export function safeOAuthUrl(value) {
    const validated = safeExternalUrl(value);
    if (!validated) return null;
    const parsed = new URL(validated);
    if (parsed.protocol === 'https:') return parsed.href;
    if (
        parsed.protocol === 'http:' &&
        (parsed.hostname === 'localhost' || parsed.hostname === '127.0.0.1')
    ) {
        return parsed.href;
    }
    return null;
}
