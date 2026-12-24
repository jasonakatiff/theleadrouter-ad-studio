import { useEffect } from 'react';
import { beforeEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { CampaignProvider, useCampaign } from '../context/CampaignContext';
import AdSetStep from './AdSetStep';

const mocks = vi.hoisted(() => ({
    getPixels: vi.fn(),
    getCustomAudiences: vi.fn(),
    getAdSets: vi.fn(),
    showError: vi.fn(),
}));

vi.mock('../context/AuthContext', () => ({
    useAuth: () => ({ user: { id: 'test-user' } }),
}));
vi.mock('../context/ToastContext', () => ({
    useToast: () => ({ showError: mocks.showError }),
}));
vi.mock('../lib/facebookApi', () => ({
    getPixels: mocks.getPixels,
    getCustomAudiences: mocks.getCustomAudiences,
    getAdSets: mocks.getAdSets,
}));
vi.mock('./LocationPicker', () => ({
    LocationPicker: () => <div data-testid="mock-location-picker" />,
}));
vi.mock('./PlacementPicker', () => ({
    PlacementPicker: () => <div data-testid="mock-placement-picker" />,
}));

function SeededAdSetStep() {
    const { selectedAdAccount, setState } = useCampaign();
    useEffect(() => {
        setState((prev) => ({
            ...prev,
            selectedAdAccount: {
                id: 'act_123',
                currency: 'USD',
                minDailyBudget: 100,
                timezone: 'UTC',
            },
            campaignData: {
                ...prev.campaignData,
                name: 'Test Camp',
                objective: 'OUTCOME_SALES',
                budgetType: 'ABO',
            },
        }));
    }, [setState]);
    if (!selectedAdAccount) return null;
    return <AdSetStep onNext={vi.fn()} onBack={vi.fn()} />;
}

beforeEach(() => {
    vi.clearAllMocks();
    mocks.getPixels.mockResolvedValue([{ id: 'px_1', name: 'Main Pixel' }]);
    mocks.getAdSets.mockResolvedValue([]);
    mocks.getCustomAudiences.mockResolvedValue([
        { id: 'aud_1', name: 'Purchasers', subtype: 'CUSTOM' },
        { id: 'aud_2', name: 'US 1%', subtype: 'LOOKALIKE' },
    ]);
});

it('loads custom audiences after pixels and refreshes on demand', async () => {
    const order = [];
    mocks.getPixels.mockImplementation(async () => {
        order.push('pixels');
        return [{ id: 'px_1', name: 'Main Pixel' }];
    });
    mocks.getCustomAudiences.mockImplementation(async (_account, opts) => {
        order.push(opts?.refresh ? 'audiences:refresh' : 'audiences');
        return opts?.refresh
            ? [{ id: 'aud_3', name: 'Fresh Audience', subtype: 'CUSTOM' }]
            : [
                  { id: 'aud_1', name: 'Purchasers', subtype: 'CUSTOM' },
                  { id: 'aud_2', name: 'US 1%', subtype: 'LOOKALIKE' },
              ];
    });

    render(
        <CampaignProvider>
            <SeededAdSetStep />
        </CampaignProvider>,
    );

    const refreshBtn = await screen.findByRole('button', { name: /Refresh audiences \(2\)/i });
    expect(order).toEqual(['pixels', 'audiences']);

    const includeInput = screen.getByLabelText('Include Custom Audiences / lookalikes');
    fireEvent.focus(includeInput);
    expect(screen.getByRole('option', { name: 'Purchasers' })).toBeVisible();
    expect(screen.getByRole('option', { name: 'US 1% (Lookalike)' })).toBeVisible();

    fireEvent.click(refreshBtn);
    await waitFor(() =>
        expect(mocks.getCustomAudiences).toHaveBeenLastCalledWith('act_123', { refresh: true }),
    );
    expect(await screen.findByRole('button', { name: /Refresh audiences \(1\)/i })).toBeVisible();
});

it('surfaces an inline custom audiences error and allows retrying', async () => {
    mocks.getCustomAudiences
        .mockRejectedValueOnce(new Error('Request budget busy'))
        .mockResolvedValueOnce([{ id: 'aud_1', name: 'Recovered List', subtype: 'CUSTOM' }]);

    render(
        <CampaignProvider>
            <SeededAdSetStep />
        </CampaignProvider>,
    );

    expect(await screen.findByText('Request budget busy')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: /Refresh audiences \(0\)/i }));

    expect(await screen.findByRole('button', { name: /Refresh audiences \(1\)/i })).toBeVisible();
});
