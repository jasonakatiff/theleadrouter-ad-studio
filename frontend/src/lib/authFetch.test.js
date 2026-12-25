import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { authenticatedFetch, resetRefreshState } from './authFetch';

describe('authenticatedFetch', () => {
    let store;

    beforeEach(() => {
        resetRefreshState();
        store = {
            accessToken: 'expired-access-token',
            refreshToken: 'valid-refresh-token',
        };
        localStorage.getItem.mockImplementation((k) => store[k] ?? null);
        localStorage.setItem.mockImplementation((k, v) => {
            store[k] = String(v);
        });
    });

    afterEach(() => {
        vi.restoreAllMocks();
    });

    it('refreshes the access token once on 401 and retries with the new token', async () => {
        const fetchMock = vi.spyOn(globalThis, 'fetch')
            .mockResolvedValueOnce({ ok: false, status: 401 })
            .mockResolvedValueOnce({
                ok: true,
                status: 200,
                json: async () => ({
                    access_token: 'fresh-access-token',
                    refresh_token: 'rotated-refresh-token',
                }),
            })
            .mockResolvedValueOnce({
                ok: true,
                status: 200,
                json: async () => ({ ok: true }),
            });

        const response = await authenticatedFetch('http://localhost:8000/api/v1/delivery/jobs', {
            method: 'GET',
        });

        expect(response.status).toBe(200);
        expect(fetchMock).toHaveBeenCalledTimes(3);
        expect(fetchMock.mock.calls[0][1].headers.Authorization).toBe('Bearer expired-access-token');
        expect(fetchMock.mock.calls[1][0]).toContain('/auth/refresh');
        expect(fetchMock.mock.calls[2][1].headers.Authorization).toBe('Bearer fresh-access-token');
        expect(store.accessToken).toBe('fresh-access-token');
        expect(store.refreshToken).toBe('rotated-refresh-token');
    });

    it('shares one in-flight refresh across concurrent 401 requests', async () => {
        let refreshCalls = 0;
        vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, opts) => {
            if (url.includes('/auth/refresh')) {
                refreshCalls += 1;
                return {
                    ok: true,
                    status: 200,
                    json: async () => ({ access_token: 'shared-fresh-token' }),
                };
            }
            if (opts.headers.Authorization === 'Bearer expired-access-token') {
                return { ok: false, status: 401 };
            }
            return { ok: true, status: 200, json: async () => ({ ok: true }) };
        });

        const [r1, r2] = await Promise.all([
            authenticatedFetch('http://localhost:8000/api/v1/facebook/accounts'),
            authenticatedFetch('http://localhost:8000/api/v1/creatives'),
        ]);

        expect(r1.status).toBe(200);
        expect(r2.status).toBe(200);
        expect(refreshCalls).toBe(1);
    });
});
