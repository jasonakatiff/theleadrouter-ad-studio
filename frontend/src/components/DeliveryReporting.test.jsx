Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value() {
        this.open = true;
    },
});
Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value() {
        this.open = false;
    },
});

import { beforeEach, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { DeliveryReporting } from './DeliveryReporting';

const mocks = vi.hoisted(() => ({
    deliveryRequest: vi.fn(),
    showSuccess: vi.fn(),
    showError: vi.fn(),
}));

vi.mock('../context/ToastContext', () => ({
    useToast: () => ({ showSuccess: mocks.showSuccess, showError: mocks.showError }),
}));
vi.mock('../lib/delivery', async (original) => ({
    ...(await original()),
    deliveryRequest: mocks.deliveryRequest,
}));

const mockReport = {
    data: [
        {
            id: 'r1',
            name: 'Video Hook Winner',
            account_id: 'act_123',
            fb_ad_id: '9001',
            effective_status: 'ACTIVE',
            report_date: '2026-12-06',
            currency: 'USD',
            account_timezone: 'UTC',
            impressions: '2000',
            clicks: '80',
            spend: '40.00',
            outbound_clicks: '50',
            video_3s_views: '900',
            thruplays: '360',
            engagements: '120',
            actions: [{ action_type: 'offsite_conversion.fb_pixel_lead', value: '5' }],
            action_values: [],
            quality_ranking: 'ABOVE_AVERAGE',
            creative_created_by_name: 'Alice',
            launched_by_name: 'Jason',
            creative_snapshot: {
                source_type: 'external_upload',
                metadata_revision: 1,
                metadata: { visual_style: 'ugc', messaging_angle: 'pain relief' },
            },
            imported_at: '2026-12-06T12:00:00Z',
        },
    ],
    pagination: { total: 1, limit: 500, offset: 0, hasMore: false },
};

beforeEach(() => {
    vi.clearAllMocks();
    mocks.deliveryRequest.mockImplementation(async (path, opts) => {
        if (path === '/report-views' && !opts?.method) {
            return { views: [], default_view_id: null };
        }
        if (path === '/report-views' && opts?.method === 'POST') {
            return { id: 'saved-1', ...opts.body };
        }
        if (path === '/report-views/saved-1' && opts?.method === 'DELETE') {
            return null;
        }
        return mockReport;
    });
});

it('renders Facebook Performance default view, switches presets, and saves/deletes custom views', async () => {
    render(
        <MemoryRouter>
            <DeliveryReporting />
        </MemoryRouter>,
    );

    expect(await screen.findByText('Video Hook Winner')).toBeVisible();
    expect(screen.getByText(/Creator: Alice/)).toBeVisible();
    expect(screen.getByText('Results from 1 ad')).toBeVisible();

    // Switch to Facebook's Video Engagement preset
    fireEvent.click(screen.getByRole('button', { name: /Columns: Performance/i }));
    fireEvent.click(screen.getByRole('menuitem', { name: /Video Engagement/i }));
    expect(await screen.findByText('Hook rate (3s)')).toBeVisible();
    expect(screen.getAllByText('45.00%')).toHaveLength(2); // row + totals footer (900 / 2000)

    // Open Save View modal and save a custom view
    fireEvent.click(screen.getByRole('button', { name: /Save view/i }));
    fireEvent.change(screen.getByLabelText('View name'), {
        target: { value: 'My Video Check' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Save & apply view/i }));

    await waitFor(() =>
        expect(mocks.deliveryRequest).toHaveBeenCalledWith(
            '/report-views',
            expect.objectContaining({
                method: 'POST',
                body: expect.objectContaining({ name: 'My Video Check' }),
            }),
        ),
    );
    expect(await screen.findByRole('button', { name: /Columns: My Video Check/i })).toBeVisible();

    // Delete the saved view via confirmation modal
    fireEvent.click(screen.getByRole('button', { name: /Columns: My Video Check/i }));
    fireEvent.click(screen.getByRole('button', { name: 'Delete view My Video Check' }));
    fireEvent.click(screen.getByRole('button', { name: 'Delete view' }));

    await waitFor(() =>
        expect(mocks.deliveryRequest).toHaveBeenCalledWith('/report-views/saved-1', {
            method: 'DELETE',
        }),
    );
});
