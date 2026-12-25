const API_ROOT = import.meta.env.VITE_API_URL || 'http://localhost:8000/api/v1';

let inFlightRefresh = null;

export function resetRefreshState() {
    inFlightRefresh = null;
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
            if (!response.ok) return null;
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
    if (response.status === 401 && localStorage.getItem('refreshToken')) {
        const refreshed = await refreshSessionToken();
        if (refreshed) {
            response = await fetch(url, withToken(refreshed));
        }
    }
    return response;
}
