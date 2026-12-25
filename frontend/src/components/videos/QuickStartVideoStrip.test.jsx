import React from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { QuickStartVideoStrip } from './QuickStartVideoStrip';
import { WalkthroughVideoCard } from './WalkthroughVideoCard';

const sampleVideos = [
    {
        id: 'welcome-01-how-ad-studio-works',
        series: 'onboarding',
        topic: 'onboarding',
        title: 'Welcome to Ad Studio: How Media Buyers & AI Agents Run Ads Together',
        summary: 'Shared creative data layer for human buyers and AI agents.',
        whyUseIt: 'Store creative DNA at launch and link performance back.',
        whereToUseIt: 'Dashboard, Setup Wizard, and Help & API Docs.',
        useCases: ['Onboard media buyers and AI agents side by side'],
        durationSec: 78,
        chapters: [
            { timeSec: 0, label: 'Shared Workspace Overview' },
            { timeSec: 18, label: 'Creative Library & Metadata' },
            { timeSec: 36, label: 'Guarded Posting Queue' },
        ],
        videoUrl: 'https://videos.theleadrouter.com/ad-studio/welcome-01-how-ad-studio-works/v1/video.mp4',
        posterUrl: 'https://videos.theleadrouter.com/ad-studio/welcome-01-how-ad-studio-works/v1/poster.jpg',
        thumbnailUrl: 'https://videos.theleadrouter.com/ad-studio/welcome-01-how-ad-studio-works/v1/thumb-1280x720.jpg',
        captionsUrl: 'https://videos.theleadrouter.com/ad-studio/welcome-01-how-ad-studio-works/v1/captions.vtt',
        localCaptionsPath: '/videos/welcome-01-how-ad-studio-works.vtt',
        r2Version: 1,
    },
];

beforeEach(() => {
    HTMLDialogElement.prototype.showModal = vi.fn(function showModalMock() {
        this.setAttribute('open', '');
    });
    HTMLDialogElement.prototype.close = vi.fn(function closeMock() {
        this.removeAttribute('open');
        this.dispatchEvent(new Event('close'));
    });
    HTMLMediaElement.prototype.play = vi.fn(() => Promise.resolve());
});

afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
});

describe('WalkthroughVideoCard & QuickStartVideoStrip', () => {
    it('activates cross-origin R2 video without crossOrigin attribute and binds same-origin VTT track', () => {
        const { container } = render(
            <MemoryRouter>
                <WalkthroughVideoCard video={sampleVideos[0]} docsHref="/help" />
            </MemoryRouter>,
        );

        expect(container.querySelector('video')).toBeNull();

        fireEvent.click(
            screen.getByRole('button', {
                name: /Play walkthrough video: Welcome to Ad Studio/i,
            }),
        );

        const videoEl = container.querySelector('video');
        expect(videoEl).not.toBeNull();
        expect(videoEl.getAttribute('src')).toBe(sampleVideos[0].videoUrl);
        expect(videoEl.hasAttribute('crossorigin')).toBe(false);

        const trackEl = container.querySelector('track[kind="captions"]');
        expect(trackEl).not.toBeNull();
        expect(trackEl.getAttribute('src')).toBe('/videos/welcome-01-how-ad-studio-works.vtt');
    });

    it('seeks chapters and expands why/where guidance', () => {
        render(
            <MemoryRouter>
                <WalkthroughVideoCard video={sampleVideos[0]} />
            </MemoryRouter>,
        );

        const chapterBtn = screen.getByRole('button', { name: /0:18 Creative Library & Metadata/i });
        fireEvent.click(chapterBtn);
        expect(chapterBtn).toHaveAttribute('aria-current', 'true');

        fireEvent.click(screen.getByRole('button', { name: /Why & where to use/i }));
        expect(screen.getByText(/Store creative DNA at launch/i)).toBeInTheDocument();
    });

    it('opens the native modal dialog from QuickStartVideoStrip', () => {
        render(
            <MemoryRouter>
                <QuickStartVideoStrip videos={sampleVideos} />
            </MemoryRouter>,
        );

        fireEvent.click(
            screen.getByRole('button', {
                name: /Play quick-start walkthrough: Welcome to Ad Studio/i,
            }),
        );

        expect(HTMLDialogElement.prototype.showModal).toHaveBeenCalledTimes(1);
    });

    it('links directly to YouTube and timestamped chapter URLs when youtubeUrl is published', () => {
        const ytVideo = {
            ...sampleVideos[0],
            youtubeVideoId: 'vid98765',
            youtubeUrl: 'https://youtu.be/vid98765',
        };

        render(
            <MemoryRouter>
                <WalkthroughVideoCard video={ytVideo} />
                <QuickStartVideoStrip videos={[ytVideo]} />
            </MemoryRouter>,
        );

        const stripLink = screen.getByRole('link', {
            name: /Watch on YouTube: Welcome to Ad Studio.*1:18/i,
        });
        expect(stripLink).toHaveAttribute('href', 'https://youtu.be/vid98765');
        expect(stripLink).toHaveAttribute('target', '_blank');

        const chapterLink = screen.getByRole('link', { name: /0:18 Creative Library & Metadata/i });
        expect(chapterLink).toHaveAttribute('href', 'https://youtu.be/vid98765?t=18s');
    });
});
