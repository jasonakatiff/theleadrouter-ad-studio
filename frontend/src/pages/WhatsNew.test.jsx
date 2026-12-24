import React from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import WhatsNew from './WhatsNew';
import { clearWhatsNewMemoryCache } from '../features/whats-new/useWhatsNewUnread';

vi.mock('../context/AuthContext', () => ({
    useAuth: vi.fn(),
}));

import { useAuth } from '../context/AuthContext';

const sampleReleases = [
    {
        id: '2026-12-24-knowledge-hub-and-whats-new',
        date: '2026-12-24',
        category: 'new',
        title: 'Knowledge Hub & Feature Release Popups',
        description: 'Watch feature release videos inline and explore playbooks.',
        details: ['Watch short release videos inline.', 'Filter releases by category or video.'],
        highlight: true,
        audiences: ['admin', 'editor', 'viewer'],
        video: {
            id: 'release-knowledge-hub-and-whats-new',
            series: 'feature',
            topic: 'onboarding',
            title: 'Knowledge Hub & Feature Release Updates',
            summary: 'Quick tour of Knowledge Hub and What’s New.',
            whyUseIt: 'Stay current with every shipped workflow.',
            whereToUseIt: 'Sidebar → What’s New and Knowledge Hub.',
            useCases: ['Watch feature release updates'],
            durationSec: 45,
            chapters: [{ timeSec: 0, label: 'Overview' }],
            videoUrl: 'https://videos.theleadrouter.com/ad-studio/release-knowledge-hub-and-whats-new/v1/video.mp4',
            posterUrl: 'https://videos.theleadrouter.com/ad-studio/release-knowledge-hub-and-whats-new/v1/poster.jpg',
            thumbnailUrl: 'https://videos.theleadrouter.com/ad-studio/release-knowledge-hub-and-whats-new/v1/thumb-1280x720.jpg',
            localCaptionsPath: '/videos/release-knowledge-hub-and-whats-new.vtt',
            docAnchors: ['getting-started'],
        },
        links: [{ label: 'Open Knowledge Hub', href: '/knowledge-hub' }],
    },
    {
        id: '2026-12-18-meta-audiences',
        date: '2026-12-18',
        category: 'improved',
        title: 'Meta Custom Audience Discovery',
        description: 'Reliable custom audience loading across accounts.',
        details: ['Loads custom audiences consistently.'],
        highlight: false,
        audiences: ['admin', 'editor', 'viewer'],
        video: null,
        links: [{ label: 'Open Facebook Campaigns', href: '/facebook-campaigns' }],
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
    useAuth.mockReturnValue({
        user: { id: 7, email: 'admin@example.com', role: 'admin' },
    });
    Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
});

describe('WhatsNew page', () => {
    it('groups releases by month, filters by With video and category, and marks releases seen', () => {
        render(
            <MemoryRouter initialEntries={['/whats-new']}>
                <WhatsNew releasesOverride={sampleReleases} />
            </MemoryRouter>,
        );

        expect(screen.getByRole('heading', { name: "What's New" })).toBeInTheDocument();
        expect(screen.getByText('December 2026')).toBeInTheDocument();
        expect(screen.getByText('Knowledge Hub & Feature Release Popups')).toBeInTheDocument();
        expect(screen.getByText('Meta Custom Audience Discovery')).toBeInTheDocument();

        fireEvent.click(screen.getByRole('button', { name: /With video/i }));
        expect(screen.getByText('Knowledge Hub & Feature Release Popups')).toBeInTheDocument();
        expect(screen.queryByText('Meta Custom Audience Discovery')).toBeNull();

        fireEvent.click(screen.getByRole('button', { name: /Improved/i }));
        expect(screen.getByText('Meta Custom Audience Discovery')).toBeInTheDocument();
        expect(screen.queryByText('Knowledge Hub & Feature Release Popups')).toBeNull();

        const stored = JSON.parse(window.localStorage.getItem('adstudio:whats-new-seen:v1:user-7'));
        expect(stored).toEqual([
            '2026-12-24-knowledge-hub-and-whats-new',
            '2026-12-18-meta-audiences',
        ]);
    });

    it('auto-expands and highlights the hash-targeted release entry', () => {
        render(
            <MemoryRouter initialEntries={['/whats-new#2026-12-18-meta-audiences']}>
                <WhatsNew releasesOverride={sampleReleases} />
            </MemoryRouter>,
        );

        expect(screen.getByText('Loads custom audiences consistently.')).toBeInTheDocument();
        expect(screen.getByRole('link', { name: /Open Facebook Campaigns/i })).toBeInTheDocument();
    });
});
