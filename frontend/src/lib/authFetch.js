const API_ROOT = import.meta.env.VITE_API_URL || 'http://localhost:8000/api/v1';

export const AUTH_EXPIRED_EVENT = 'adstudio:auth-expired';

let inFlightRefresh = null;

export function resetRefreshState() {
    inFlightRefresh = null;
}

export function isAuthFailure(error) {
    return Boolean(
        error && (error.isAuthError || error.status === 401 || error.status === 403),
    );
}

function expireSession() {
    localStorage.removeItem('accessToken');
    localStorage.removeItem('refreshToken');
    if (typeof window !== 'undefined') {
        window.dispatchEvent(new CustomEvent(AUTH_EXPIRED_EVENT));
    }
}

export async function refreshSessionToken() {
    if (inFlightRefresh) return inFlightRefresh;
    const refreshToken = localStorage.getItem('refreshToken');
    if (!refreshToken) return null;

    inFlightRefresh = (async () => {
        try {
            const response = await fetch(`${API_ROOT}/auth/refresh`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ refresh_token: refreshToken }),
            });
            if (!response.ok) {
                if (response.status === 401 || response.status === 403) {
                    expireSession();
                }
                return null;
            }
            const data = await response.json();
            if (!data?.access_token) return null;
            localStorage.setItem('accessToken', data.access_token);
            if (data.refresh_token) {
                localStorage.setItem('refreshToken', data.refresh_token);
            }
            return data.access_token;
        } catch {
            return null;
        }
    })();

    try {
        return await inFlightRefresh;
    } finally {
        inFlightRefresh = null;
    }
}

export async function authenticatedFetch(url, options = {}) {
    const withToken = (token) => ({
        ...options,
        headers: {
            ...options.headers,
            ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
    });

    const initialToken = localStorage.getItem('accessToken');
    let response = await fetch(url, withToken(initialToken));
    if (response.status === 401) {
        if (localStorage.getItem('refreshToken')) {
            const refreshed = await refreshSessionToken();
            if (refreshed) {
                response = await fetch(url, withToken(refreshed));
            }
        } else if (initialToken) {
            expireSession();
        }
    }
    return response;
}
