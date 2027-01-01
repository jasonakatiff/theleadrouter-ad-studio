import { useEffect } from 'react';
import { beforeEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { CampaignProvider, useCampaign } from '../context/CampaignContext';
import AdCreativeStep from './AdCreativeStep';

const mocks = vi.hoisted(() => ({
    suggestGroups: vi.fn(),
    getPages: vi.fn(),
    getInstagramAccounts: vi.fn(),
    facebookRequest: vi.fn(),
    showError: vi.fn(),
    showSuccess: vi.fn(),
}));

vi.mock('../context/AuthContext', () => ({
    useAuth: () => ({ user: { id: 'test-user' } }),
}));
vi.mock('../context/ToastContext', () => ({
    useToast: () => ({ showError: mocks.showError, showSuccess: mocks.showSuccess }),
}));
vi.mock('../lib/facebookApi', () => ({
    getPages: mocks.getPages,
    getInstagramAccounts: mocks.getInstagramAccounts,
    facebookRequest: mocks.facebookRequest,
}));
vi.mock('../lib/creatives', async (original) => ({
    ...(await original()),
    suggestCreativeGroups: mocks.suggestGroups,
}));
vi.mock('./CreativePicker', () => ({
    CreativePicker: ({ selected, onChange }) => (
        <div data-testid="mock-creative-picker">
            <span data-testid="picker-count">{selected.length} selected</span>
            <button
                type="button"
                onClick={() =>
                    onChange((prev) => [
                        ...prev,
                        {
                            id: `c-${prev.length + 1}`,
                            creativeAssetId: `c-${prev.length + 1}`,
                            name: `creative-${prev.length + 1}.png`,
                            mediaType: 'image',
                            previewUrl: `https://example.com/c-${prev.length + 1}.png`,
                            asset: { id: `c-${prev.length + 1}`, analysis_status: 'ready' },
                        },
                    ])
                }
            >
                Add mock creative
            </button>
        </div>
    ),
}));
vi.mock('./TrackingParameters', () => ({
    TrackingParameters: () => <div data-testid="mock-tracking" />,
}));

function SeededStep({ initialState, onNext = vi.fn() }) {
    const { selectedAdAccount, setState } = useCampaign();
    useEffect(() => {
        setState((prev) => ({
            ...prev,
            selectedAdAccount: { id: 'act_123', currency: 'USD', minDailyBudget: 100 },
            campaignData: { ...prev.campaignData, name: 'Test Camp', budgetType: 'ABO' },
            adsetData: {
                ...prev.adsetData,
                id: 'base-adset',
                name: 'Prospecting',
                dailyBudget: '50',
                ...(initialState?.adsetData || {}),
            },
            creativeData: {
                ...prev.creativeData,
                pageId: 'page_1',
                websiteUrl: 'https://example.com/offer',
                bodies: ['Default body'],
                headlines: ['Default headline'],
                description: 'Default desc',
                ...(initialState?.creativeData || {}),
            },
        }));
    }, [initialState, setState]);
    if (!selectedAdAccount) return null;
    return <AdCreativeStep onNext={onNext} onBack={vi.fn()} />;
}

function renderStep(initialState = {}, onNext = vi.fn()) {
    return render(
        <CampaignProvider>
            <SeededStep initialState={initialState} onNext={onNext} />
        </CampaignProvider>,
    );
}

const fourCreatives = [1, 2, 3, 4].map((n) => ({
    id: `c-${n}`,
    creativeAssetId: `c-${n}`,
    name: `ad-${n}.png`,
    mediaType: 'image',
    previewUrl: `https://example.com/ad-${n}.png`,
    asset: { id: `c-${n}`, analysis_status: 'ready' },
}));

beforeEach(() => {
    vi.clearAllMocks();
    mocks.getPages.mockResolvedValue([{ id: 'page_1', name: 'Test Page' }]);
    mocks.getInstagramAccounts.mockResolvedValue([]);
    mocks.facebookRequest.mockResolvedValue({ urlParameters: null });
});

it('splits creatives evenly by group count and ads per group', async () => {
    renderStep({ creativeData: { creatives: fourCreatives } });
    fireEvent.click(screen.getByRole('button', { name: /Even Split/i }));

    expect(await screen.findByText('Ad Groups (2)')).toBeVisible();
    expect(screen.getByText(/4 ads will be created across 2 ad sets/i)).toBeVisible();

    fireEvent.click(screen.getByRole('button', { name: 'Ads per ad group' }));
    fireEvent.change(screen.getByLabelText('Max ads per ad group'), { target: { value: '1' } });
    expect(await screen.findByText('Ad Groups (4)')).toBeVisible();
});

it('calls AI grouping endpoint and renders rationale and group names in Smart AI Split', async () => {
    mocks.suggestGroups.mockResolvedValueOnce({
        model: 'gemini-2.5-flash',
        groups: [
            {
                label: 'UGC Testimonials',
                name: 'Prospecting - UGC Testimonials',
                rationale: 'Handheld presenter videos with social proof.',
                creative_ids: ['c-1', 'c-2'],
            },
            {
                label: 'Studio Product',
                name: 'Prospecting - Studio Product',
                rationale: 'Clean studio product photos with bold offer text.',
                creative_ids: ['c-3', 'c-4'],
            },
        ],
    });
    renderStep({ creativeData: { creatives: fourCreatives } });
    fireEvent.click(screen.getByRole('button', { name: /Smart AI Split/i }));
    fireEvent.click(screen.getByRole('button', { name: /Split with AI/i }));

    await waitFor(() =>
        expect(mocks.suggestGroups).toHaveBeenCalledWith({
            creativeIds: ['c-1', 'c-2', 'c-3', 'c-4'],
            groupCount: 2,
            baseName: 'Prospecting',
        }),
    );
    expect(await screen.findByLabelText('Ad Group 1 Name *')).toHaveValue(
        'Prospecting - UGC Testimonials',
    );
    expect(screen.getByLabelText('Ad Group 2 Name *')).toHaveValue(
        'Prospecting - Studio Product',
    );
    expect(screen.getByText('Handheld presenter videos with social proof.')).toBeVisible();
});

it('allows adding manual ad groups and cloning copy without media', async () => {
    renderStep({ creativeData: { creatives: [fourCreatives[0]] } });
    fireEvent.click(screen.getByRole('button', { name: /Manual Ad Groups/i }));

    // Edit headline, primary text, and description on Group 1
    const bodyInput = await screen.findByLabelText('Primary text 1');
    const headlineInput = screen.getByLabelText('Headline 1');
    const descInput = screen.getByLabelText('Description');
    fireEvent.change(bodyInput, { target: { value: 'Winning body copy' } });
    fireEvent.change(headlineInput, { target: { value: 'Winning headline' } });
    fireEvent.change(descInput, { target: { value: 'Winning description' } });

    expect(screen.getByTestId('picker-count')).toHaveTextContent('1 selected');

    // Clone Group 1 -> Group 2 gets identical copy and 0 media, expanded and ready for upload
    fireEvent.click(screen.getByRole('button', { name: /Clone \(keep copy\)/i }));

    expect(await screen.findByDisplayValue('Prospecting - Group 2')).toBeVisible();
    expect(screen.getByLabelText('Primary text 1')).toHaveValue('Winning body copy');
    expect(screen.getByLabelText('Headline 1')).toHaveValue('Winning headline');
    expect(screen.getByLabelText('Description')).toHaveValue('Winning description');
    expect(screen.getByTestId('picker-count')).toHaveTextContent('0 selected');

    // Add a fresh blank ad group via "+ Add Ad Group"
    fireEvent.click(screen.getByRole('button', { name: /Add Ad Group/i }));
    expect(await screen.findByDisplayValue('Prospecting - Group 3')).toBeVisible();
    expect(screen.getByLabelText('Headline 1')).toHaveValue('');
});

it('disables multi-group modes when Step 3 selected an existing Meta ad set', async () => {
    renderStep({ adsetData: { isExisting: true, fbAdsetId: 'existing_1' } });
    await waitFor(() => {
        expect(screen.getByRole('button', { name: /Even Split/i })).toBeDisabled();
        expect(screen.getByRole('button', { name: /Smart AI Split/i })).toBeDisabled();
        expect(screen.getByRole('button', { name: /Manual Ad Groups/i })).toBeDisabled();
    });
});

it('loads the selected Facebook Page Instagram account and refreshes when Page changes', async () => {
    mocks.getPages.mockResolvedValue([
        { id: '111', name: 'Brand One' },
        { id: '222', name: 'Brand Two' },
    ]);
    mocks.getInstagramAccounts.mockImplementation(async (_account, opts) => {
        if (opts?.pageId === '111') {
            return [
                { id: 'ig_111', username: 'brand_one_ig', is_page_account: true },
                { id: 'ig_shared', username: 'alpha_shared', is_page_account: false },
            ];
        }
        if (opts?.pageId === '222') {
            return [{ id: 'ig_222', username: 'brand_two_ig', is_page_account: true }];
        }
        return [];
    });

    renderStep({ creativeData: { pageId: '111', instagramId: 'ig_111' } });

    await waitFor(() =>
        expect(mocks.getInstagramAccounts).toHaveBeenCalledWith('act_123', {
            pageId: '111',
            refresh: false,
        }),
    );

    const igInput = screen.getByLabelText('Instagram account');
    await waitFor(() => expect(igInput).toHaveValue('@brand_one_ig (Page Instagram)'));

    fireEvent.focus(igInput);
    const igListbox = screen.getByRole('listbox', { name: 'Instagram account' });
    const options = within(igListbox)
        .getAllByRole('option')
        .map((el) => el.textContent);
    expect(options).toEqual([
        'Use Facebook Page (default)',
        '@brand_one_ig (Page Instagram)',
        '@alpha_shared',
    ]);
    fireEvent.keyDown(igInput, { key: 'Escape' });

    const pageInput = screen.getByLabelText('Facebook Page');
    fireEvent.focus(pageInput);
    fireEvent.click(screen.getByRole('option', { name: 'Brand Two' }));

    await waitFor(() =>
        expect(mocks.getInstagramAccounts).toHaveBeenCalledWith('act_123', {
            pageId: '222',
            refresh: false,
        }),
    );
    await waitFor(() => expect(igInput).toHaveValue('Use Facebook Page (default)'));
});

it('displays Page-Backed Instagram accounts and keeps IG usable when re-selecting the same Page', async () => {
    mocks.getPages.mockResolvedValue([{ id: '529080253625111', name: 'Fire Pit Safety' }]);
    mocks.getInstagramAccounts.mockResolvedValue([
        {
            id: '17841472317881648',
            username: '',
            name: 'Fire Pit Safety',
            is_page_account: true,
            is_page_backed: true,
        },
    ]);

    renderStep({ creativeData: { pageId: '529080253625111', instagramId: null } });

    const igInput = screen.getByLabelText('Instagram account');
    await waitFor(() => expect(igInput).toBeEnabled());
    expect(igInput).toHaveValue('Use Facebook Page (default)');

    fireEvent.focus(igInput);
    const igListbox = screen.getByRole('listbox', { name: 'Instagram account' });
    const options = within(igListbox)
        .getAllByRole('option')
        .map((el) => el.textContent);
    expect(options).toEqual([
        'Use Facebook Page (default)',
        'Fire Pit Safety (Use Facebook Page)',
    ]);

    fireEvent.click(screen.getByRole('option', { name: 'Fire Pit Safety (Use Facebook Page)' }));
    expect(igInput).toHaveValue('Fire Pit Safety (Use Facebook Page)');

    // Re-selecting the same Facebook Page must not leave the Instagram selector stuck loading.
    const pageInput = screen.getByLabelText('Facebook Page');
    fireEvent.focus(pageInput);
    fireEvent.click(screen.getByRole('option', { name: 'Fire Pit Safety' }));
    expect(igInput).toBeEnabled();
});

it('only bypasses cache once when Refresh Instagram is clicked', async () => {
    mocks.getPages.mockResolvedValue([
        { id: '111', name: 'Page One' },
        { id: '222', name: 'Page Two' },
    ]);
    mocks.getInstagramAccounts.mockResolvedValue([]);

    renderStep({ creativeData: { pageId: '111', instagramId: null } });

    await waitFor(() =>
        expect(mocks.getInstagramAccounts).toHaveBeenCalledWith('act_123', {
            pageId: '111',
            refresh: false,
        }),
    );

    fireEvent.click(screen.getByRole('button', { name: /Refresh Instagram/i }));
    await waitFor(() =>
        expect(mocks.getInstagramAccounts).toHaveBeenCalledWith('act_123', {
            pageId: '111',
            refresh: true,
        }),
    );

    const pageInput = screen.getByLabelText('Facebook Page');
    fireEvent.focus(pageInput);
    fireEvent.click(screen.getByRole('option', { name: 'Page Two' }));

    await waitFor(() =>
        expect(mocks.getInstagramAccounts).toHaveBeenLastCalledWith('act_123', {
            pageId: '222',
            refresh: false,
        }),
    );
});
