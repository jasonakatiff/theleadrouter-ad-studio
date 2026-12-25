import { afterEach, expect, it, vi } from 'vitest';
import { createFacebookCampaign, facebookRequest } from './facebookApi';

afterEach(() => {
    vi.restoreAllMocks();
});

it('extracts structured detail.error messages without [object Object] and attaches status/code', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce({
        ok: false,
        status: 429,
        json: async () => ({
            detail: {
                error: {
                    code: 'REQUEST_BUDGET_BUSY',
                    message: 'Facebook request budget is busy; work has been deferred',
                },
            },
        }),
    });

    await expect(createFacebookCampaign({ name: 'Test' }, 'act_123')).rejects.toMatchObject({
        message: 'Facebook request budget is busy; work has been deferred',
        status: 429,
        code: 'REQUEST_BUDGET_BUSY',
    });
});

it('extracts plain string detail messages in facebookRequest', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce({
        ok: false,
        status: 400,
        json: async () => ({ detail: 'Daily budget is below the ad account minimum.' }),
    });

    await expect(facebookRequest('/campaigns')).rejects.toMatchObject({
        message: 'Daily budget is below the ad account minimum.',
        status: 400,
    });
});
