import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, expect, test, vi } from 'vitest';
import { DeliveryNotifications } from './DeliveryNotifications';
import { deliveryRequest } from '../lib/delivery';
vi.mock('../lib/delivery', () => ({ deliveryRequest: vi.fn(), DELIVERY_NOTIFICATION_POLL_MS: 30000 }));
vi.mock('../context/ToastContext', () => ({ useToast: () => ({ showWarning: vi.fn() }) }));
vi.mock('../context/AuthContext', () => ({ useAuth: () => ({ user: { id: 'test-buyer' } }) }));
const notice = { id: 'test-notice', job_id: 'test-job', name: 'test-ad', message: 'Reconnect Meta, then retry.', status: 'failed' };
beforeEach(() => vi.clearAllMocks());
test('unread failures link to the exact job and acknowledgement persists through the API', async () => {
    deliveryRequest.mockResolvedValueOnce({ data: [notice], pagination: { total: 1 } }).mockResolvedValueOnce({ id: notice.id }).mockResolvedValue({ data: [], pagination: { total: 0 } });
    render(<MemoryRouter><DeliveryNotifications /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Posting notifications, 1 unread' }));
    expect(screen.getByRole('link', { name: 'View test-ad' })).toHaveAttribute('href', '/posting-queue?job=test-job');
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss notification for test-ad' }));
    await waitFor(() => expect(deliveryRequest).toHaveBeenCalledWith('/notifications/test-notice/read', { method: 'POST' }));
    await screen.findByText('No unread posting failures.');
});
test('notification polling failure is visible instead of reporting zero failures', async () => {
    deliveryRequest.mockRejectedValue(new Error('Notifications unavailable'));
    render(<MemoryRouter><DeliveryNotifications /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Posting notifications unavailable' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Notifications unavailable');
});
test('stops polling after a 401 auth failure instead of spamming the backend', async () => {
    vi.useFakeTimers();
    try {
        const authError = Object.assign(new Error('Could not validate credentials'), { status: 401, isAuthError: true });
        deliveryRequest.mockRejectedValue(authError);
        render(<MemoryRouter><DeliveryNotifications /></MemoryRouter>);
        await vi.advanceTimersByTimeAsync(0);
        expect(deliveryRequest).toHaveBeenCalledTimes(1);
        await vi.advanceTimersByTimeAsync(90000);
        expect(deliveryRequest).toHaveBeenCalledTimes(1);
    } finally {
        vi.useRealTimers();
    }
});
test('pauses notification polling while the tab is hidden and resumes when visible', async () => {
    vi.useFakeTimers();
    const originalVisibility = Object.getOwnPropertyDescriptor(document, 'visibilityState');
    let visibility = 'hidden';
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => visibility });
    try {
        deliveryRequest.mockResolvedValue({ data: [], pagination: { total: 0 } });
        render(<MemoryRouter><DeliveryNotifications /></MemoryRouter>);
        await vi.advanceTimersByTimeAsync(60000);
        expect(deliveryRequest).not.toHaveBeenCalled();

        visibility = 'visible';
        document.dispatchEvent(new Event('visibilitychange'));
        await vi.advanceTimersByTimeAsync(0);
        expect(deliveryRequest).toHaveBeenCalledTimes(1);
    } finally {
        if (originalVisibility) {
            Object.defineProperty(document, 'visibilityState', originalVisibility);
        } else {
            delete document.visibilityState;
        }
        vi.useRealTimers();
    }
});
