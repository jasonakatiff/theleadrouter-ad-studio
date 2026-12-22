import React from 'react';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import KnowledgeHub from '../pages/KnowledgeHub';
import { KnowledgeHubTeaser } from '../components/KnowledgeHubTeaser';

const post = (slug, categorySlug, category, publishedAt) => ({
    slug,
    title: `test-${slug}`,
    excerpt: `test excerpt ${slug}`,
    url: `https://theleadrouter.com/blog/${slug}`,
    imageUrl: `https://theleadrouter.com/images/${slug}.webp`,
    category,
    categorySlug,
    contentFormat: 'guide',
    readTime: '6 min read',
    publishedAt,
    featured: false,
    keyTakeaways: [],
});

const hub = {
    available: true,
    sourceUrl: 'https://theleadrouter.com/blog/feed.json',
    categories: [
        { slug: 'media-buying', label: 'Media Buying', description: '' },
        { slug: 'tracking', label: 'Tracking', description: '' },
    ],
    posts: [
        post('newest', 'media-buying', 'Media Buying', '2026-12-10'),
        post('middle', 'tracking', 'Tracking', '2026-11-10'),
        post('oldest', 'media-buying', 'Media Buying', '2026-10-10'),
    ],
};

const respond = (data) =>
    vi.stubGlobal(
        'fetch',
        vi.fn(async () => ({ ok: true, json: async () => ({ data }) })),
    );
const mount = (node) => render(<MemoryRouter>{node}</MemoryRouter>);

beforeEach(() => respond(hub));
afterEach(() => vi.unstubAllGlobals());

describe('Knowledge Hub page', () => {
    it('lists every playbook with a safe external link', async () => {
        mount(<KnowledgeHub />);
        const cards = await screen.findAllByRole('article');
        expect(cards).toHaveLength(3);
        const link = within(cards[0]).getByRole('link', { name: /test-newest/ });
        expect(link).toHaveAttribute('href', 'https://theleadrouter.com/blog/newest');
        expect(link).toHaveAttribute('target', '_blank');
        expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    });

    it('narrows the list by topic', async () => {
        mount(<KnowledgeHub />);
        await screen.findAllByRole('article');
        fireEvent.click(screen.getByRole('button', { name: 'Tracking' }));
        expect(screen.getAllByRole('article')).toHaveLength(1);
        expect(screen.getByText('test-middle')).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'All topics' }));
        expect(screen.getAllByRole('article')).toHaveLength(3);
    });

    it('explains when the hub is unavailable', async () => {
        respond({ ...hub, available: false, posts: [], categories: [] });
        mount(<KnowledgeHub />);
        expect(
            await screen.findByText(/playbooks are not available right now/i),
        ).toBeInTheDocument();
    });

    it('shows a retryable error when the request fails', async () => {
        vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false })));
        mount(<KnowledgeHub />);
        expect(await screen.findByRole('alert')).toHaveTextContent(/could not be loaded/i);
        expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
    });
});

describe('Login teaser', () => {
    it('shows the two newest playbooks', async () => {
        mount(<KnowledgeHubTeaser />);
        expect(await screen.findByText('test-newest')).toBeInTheDocument();
        expect(screen.getByText('test-middle')).toBeInTheDocument();
        expect(screen.queryByText('test-oldest')).not.toBeInTheDocument();
    });

    it('renders nothing when the hub is unavailable', async () => {
        respond({ ...hub, available: false, posts: [] });
        const { container } = mount(<KnowledgeHubTeaser />);
        await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
        expect(container).toBeEmptyDOMElement();
    });
});
