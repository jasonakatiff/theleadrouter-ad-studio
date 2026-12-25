import React from 'react';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { WhatsNewPopup } from './WhatsNewPopup';
import { clearWhatsNewMemoryCache } from './useWhatsNewUnread';

vi.mock('../../context/AuthContext', () => ({
    useAuth: vi.fn(),
}));

import { useAuth } from '../../context/AuthContext';

const sampleVideo = {
    id: 'release-knowledge-hub-and-whats-new',
    title: 'Knowledge Hub & Feature Release Updates',
    durationSec: 45,
    videoUrl: 'https://videos.theleadrouter.com/ad-studio/release-knowledge-hub-and-whats-new/v1/video.mp4',
    posterUrl: 'https://videos.theleadrouter.com/ad-studio/release-knowledge-hub-and-whats-new/v1/poster.jpg',
    thumbnailUrl: 'https://videos.theleadrouter.com/ad-studio/release-knowledge-hub-and-whats-new/v1/thumb-1280x720.jpg',
    localCaptionsPath: '/videos/release-knowledge-hub-and-whats-new.vtt',
    chapters: [{ timeSec: 0, label: 'Overview' }],
};

const sampleReleases = [
    {
        id: '2026-12-24-knowledge-hub-and-whats-new',
        date: '2026-12-24',
        category: 'new',
        title: 'Knowledge Hub & Feature Release Popups',
        description: 'Watch new feature release videos right from the corner card and browse operator playbooks in Knowledge Hub.',
        details: ['Watch short release videos inline.'],
        highlight: true,
        audiences: ['admin', 'editor', 'viewer'],
        video: sampleVideo,
        primaryLink: { label: 'Open Knowledge Hub', href: '/knowledge-hub' },
        links: [{ label: 'Open Knowledge Hub', href: '/knowledge-hub' }],
    },
    {
        id: '2026-12-18-agent-automation-api',
        date: '2026-12-18',
        category: 'new',
        title: 'Agent Automation API',
        description: 'Run autonomous marketing agents safely through scoped API keys.',
        details: ['Scoped API keys.'],
        highlight: true,
        audiences: ['admin'],
        video: null,
        primaryLink: { label: 'Open API Keys', href: '/settings/api-keys' },
        links: [{ label: 'Open API Keys', href: '/settings/api-keys' }],
    },
];

let store = new Map();

beforeEach(() => {
    store = new Map();
    window.localStorage.getItem.mockImplementation((key) => (store.has(key) ? store.get(key) : null));
    window.localStorage.setItem.mockImplementation((key, value) => {
        store.set(key, String(value));
    });
    window.localStorage.removeItem.mockImplementation((key) => {
        store.delete(key);
    });
    window.localStorage.clear.mockImplementation(() => {
        store.clear();
    });
    clearWhatsNewMemoryCache();
    delete document.documentElement.dataset.feedbackOpen;
    useAuth.mockReturnValue({
        user: { id: 42, email: 'operator@example.com', is_superuser: false, roles: [{ name: 'admin' }] },
        hasRole: (name) => name === 'admin',
    });
    HTMLMediaElement.prototype.play = vi.fn(() => Promise.resolve());
    HTMLMediaElement.prototype.pause = vi.fn();
});

afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
});

describe('WhatsNewPopup', () => {
    it('renders the floating bottom-right feature release card with video preview, stepper, and links', () => {
        render(
            <MemoryRouter initialEntries={['/']}>
                <WhatsNewPopup releasesOverride={sampleReleases} />
            </MemoryRouter>,
        );

        expect(screen.getByText('New: Knowledge Hub & Feature Release Popups')).toBeInTheDocument();
        expect(screen.getByText('0:45')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /\+1 more since your last update/i })).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Release notes' })).toHaveAttribute(
            'href',
            '/whats-new#2026-12-24-knowledge-hub-and-whats-new',
        );
        expect(screen.getByRole('button', { name: 'Watch video' })).toBeInTheDocument();
    });

    it('plays inline video with same-origin captions and without crossOrigin when Watch video is clicked', () => {
        const { container } = render(
            <MemoryRouter initialEntries={['/']}>
                <WhatsNewPopup releasesOverride={sampleReleases} />
            </MemoryRouter>,
        );

        fireEvent.click(screen.getByRole('button', { name: 'Watch video' }));

        const videoEl = container.querySelector('video');
        expect(videoEl).not.toBeNull();
        expect(videoEl.getAttribute('src')).toBe(sampleVideo.videoUrl);
        expect(videoEl.hasAttribute('crossorigin')).toBe(false);

        const trackEl = container.querySelector('track[kind="captions"]');
        expect(trackEl).not.toBeNull();
        expect(trackEl.getAttribute('src')).toBe('/videos/release-knowledge-hub-and-whats-new.vtt');
        expect(screen.getByRole('link', { name: 'Open Knowledge Hub' })).toBeInTheDocument();
    });

    it('steps through additional unread updates and persists dismissal', () => {
        render(
            <MemoryRouter initialEntries={['/']}>
                <WhatsNewPopup releasesOverride={sampleReleases} />
            </MemoryRouter>,
        );

        fireEvent.click(screen.getByRole('button', { name: /\+1 more since your last update/i }));
        expect(screen.getByText('New: Agent Automation API')).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Next update \(2\/2\)/i })).toBeInTheDocument();

        fireEvent.click(screen.getByRole('button', { name: 'Dismiss updates' }));
        expect(screen.queryByTestId('whats-new-popup')).toBeNull();

        const stored = JSON.parse(window.localStorage.getItem('adstudio:whats-new-seen:v1:user-42'));
        expect(stored).toContain('2026-12-24-knowledge-hub-and-whats-new');
        expect(stored).toContain('2026-12-18-agent-automation-api');
    });

    it('only displays on the Dashboard route and suppresses when Send feedback is open', () => {
        const { unmount } = render(
            <MemoryRouter initialEntries={['/knowledge-hub']}>
                <WhatsNewPopup releasesOverride={sampleReleases} />
            </MemoryRouter>,
        );
        expect(screen.queryByTestId('whats-new-popup')).toBeNull();
        unmount();

        render(
            <MemoryRouter initialEntries={['/']}>
                <WhatsNewPopup releasesOverride={sampleReleases} />
            </MemoryRouter>,
        );
        expect(screen.getByTestId('whats-new-popup')).toBeInTheDocument();

        act(() => {
            document.documentElement.dataset.feedbackOpen = 'true';
            window.dispatchEvent(new Event('adstudio:overlay-change'));
        });
        expect(screen.queryByTestId('whats-new-popup')).toBeNull();
    });

    it('filters admin-only releases away from viewer accounts', () => {
        useAuth.mockReturnValue({
            user: { id: 99, email: 'viewer@example.com', is_superuser: false, roles: [{ name: 'viewer' }] },
            hasRole: (name) => name === 'viewer',
        });

        render(
            <MemoryRouter initialEntries={['/']}>
                <WhatsNewPopup releasesOverride={sampleReleases} />
            </MemoryRouter>,
        );

        expect(screen.getByText('New: Knowledge Hub & Feature Release Popups')).toBeInTheDocument();
        expect(screen.queryByRole('button', { name: /\+1 more since your last update/i })).toBeNull();
    });

    it('links directly to YouTube when youtubeUrl is published while keeping inline fallback', () => {
        const youtubeReleases = [
            {
                ...sampleReleases[0],
                video: {
                    ...sampleVideo,
                    youtubeVideoId: 'abc123XYZ',
                    youtubeUrl: 'https://youtu.be/abc123XYZ',
                },
            },
        ];

        const { container } = render(
            <MemoryRouter initialEntries={['/']}>
                <WhatsNewPopup releasesOverride={youtubeReleases} />
            </MemoryRouter>,
        );

        const thumbLink = screen.getByRole('link', { name: /Watch on YouTube: Knowledge Hub/i });
        expect(thumbLink).toHaveAttribute('href', 'https://youtu.be/abc123XYZ');

        const cta = screen.getByRole('link', { name: 'Watch on YouTube' });
        expect(cta).toHaveAttribute('href', 'https://youtu.be/abc123XYZ');
        expect(cta).toHaveAttribute('target', '_blank');

        fireEvent.click(screen.getByRole('button', { name: 'Play inline' }));
        expect(container.querySelector('video')).not.toBeNull();
    });
});
