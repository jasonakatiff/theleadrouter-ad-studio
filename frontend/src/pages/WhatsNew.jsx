import React, { useEffect, useMemo, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { ChevronDown, ChevronRight, ExternalLink, Sparkles, Video } from 'lucide-react';
import { WalkthroughVideoCard } from '../components/videos/WalkthroughVideoCard';
import { YOUTUBE_CHANNEL } from '../content/videos';
import {
    RELEASE_CATEGORIES,
    formatReleaseDate,
    groupReleasesByMonth,
} from '../content/releases';
import { useWhatsNewUnread } from '../features/whats-new/useWhatsNewUnread';

const CATEGORY_STYLES = {
    new: 'bg-brand-soft text-brand-ink border-brand-line',
    improved: 'bg-info-soft text-info border-info-line',
    fixed: 'bg-warning-soft text-warning border-warning-line',
};

const CATEGORY_LABELS = Object.fromEntries(RELEASE_CATEGORIES.map((c) => [c.key, c.label]));

function FilterChip({ active, count, onClick, children }) {
    return (
        <button
            type="button"
            onClick={onClick}
            aria-pressed={active}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors ${
                active
                    ? 'border-brand bg-brand text-white'
                    : 'border-line bg-panel text-secondary hover:bg-subtle hover:text-foreground'
            }`}
        >
            {children}
            <span
                className={`text-[10px] font-semibold leading-none tabular-nums ${
                    active ? 'text-white/80' : 'text-muted'
                }`}
            >
                {count}
            </span>
        </button>
    );
}

function ReleaseCard({ item, focused }) {
    const [toggleState, setToggleState] = useState({ focused, open: Boolean(focused) });
    const open = toggleState.focused === focused ? toggleState.open : Boolean(focused);
    const toggleOpen = () => setToggleState({ focused, open: !open });

    const hasDetails = item.details.length > 0;
    const hasLinks = item.links.length > 0;
    const expandable = hasDetails || hasLinks;

    return (
        <article
            id={item.id}
            data-release-id={item.id}
            className={`scroll-mt-20 rounded-xl border bg-panel p-5 sm:p-6 space-y-4 transition-shadow ${
                focused ? 'border-brand ring-2 ring-brand/30' : 'border-line'
            }`}
        >
            <div className="space-y-2">
                <div className="flex flex-wrap items-center gap-2.5">
                    <span
                        className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                            CATEGORY_STYLES[item.category] || CATEGORY_STYLES.improved
                        }`}
                    >
                        {CATEGORY_LABELS[item.category] || 'Update'}
                    </span>
                    <h3 className="text-base font-semibold text-foreground">{item.title}</h3>
                    {item.date && (
                        <time dateTime={item.date} className="text-xs text-muted">
                            {formatReleaseDate(item.date)}
                        </time>
                    )}
                </div>
                <p className="text-sm leading-relaxed text-secondary">{item.description}</p>
            </div>

            {item.video && (
                <div className="max-w-xl">
                    <WalkthroughVideoCard
                        video={item.video}
                        docsHref={
                            item.video.docAnchors?.[0]
                                ? `/help#${item.video.docAnchors[0]}`
                                : '/help#walkthrough-videos'
                        }
                        compact
                    />
                </div>
            )}

            {expandable && (
                <div>
                    <button
                        type="button"
                        onClick={toggleOpen}
                        aria-expanded={open}
                        className="inline-flex items-center gap-1 text-xs font-medium text-brand-ink hover:underline"
                    >
                        {open ? 'Hide details' : 'Show details'}
                        <ChevronDown
                            size={14}
                            className={`transition-transform ${open ? 'rotate-180' : ''}`}
                            aria-hidden="true"
                        />
                    </button>

                    {open && (
                        <div className="mt-3 space-y-3">
                            {hasDetails && (
                                <ul className="space-y-1.5">
                                    {item.details.map((detail) => (
                                        <li
                                            key={detail}
                                            className="flex gap-2 text-sm leading-relaxed text-secondary"
                                        >
                                            <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-brand-ink/70" />
                                            <span>{detail}</span>
                                        </li>
                                    ))}
                                </ul>
                            )}

                            {hasLinks && (
                                <div className="flex flex-wrap items-center gap-x-4 gap-y-2 pt-1">
                                    {item.links.map((link) => (
                                        <Link
                                            key={`${link.href}-${link.label}`}
                                            to={link.href}
                                            className="inline-flex items-center gap-1 text-xs font-medium text-brand-ink hover:underline"
                                        >
                                            {link.label}
                                            <ChevronRight size={13} aria-hidden="true" />
                                        </Link>
                                    ))}
                                </div>
                            )}
                        </div>
                    )}
                </div>
            )}
        </article>
    );
}

export default function WhatsNew({ releasesOverride = null } = {}) {
    const { hash } = useLocation();
    const { releases, markSeen } = useWhatsNewUnread(
        releasesOverride ? { releases: releasesOverride } : undefined,
    );
    const targetId = hash ? decodeURIComponent(hash.replace(/^#/, '')) : null;
    const [filterState, setFilterState] = useState({ targetId, value: 'all' });
    const filter = filterState.targetId === targetId ? filterState.value : 'all';
    const setFilter = (value) => setFilterState({ targetId, value });

    useEffect(() => {
        markSeen();
    }, [markSeen]);

    useEffect(() => {
        if (!targetId) return;
        const el = document.getElementById(targetId);
        if (el && typeof el.scrollIntoView === 'function') {
            el.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
    }, [targetId]);

    const counts = useMemo(() => {
        const result = { all: releases.length, video: 0, new: 0, improved: 0, fixed: 0 };
        for (const item of releases) {
            if (item.video) result.video += 1;
            if (result[item.category] !== undefined) result[item.category] += 1;
        }
        return result;
    }, [releases]);

    const filteredReleases = useMemo(() => {
        if (filter === 'all') return releases;
        if (filter === 'video') return releases.filter((item) => Boolean(item.video));
        return releases.filter((item) => item.category === filter);
    }, [releases, filter]);

    const months = useMemo(() => groupReleasesByMonth(filteredReleases), [filteredReleases]);

    return (
        <div className="space-y-6">
            <header className="studio-page-header">
                <div>
                    <p className="studio-eyebrow inline-flex items-center gap-1.5">
                        <Sparkles size={13} aria-hidden="true" />
                        Release Notes
                    </p>
                    <h1 className="studio-heading">What&apos;s New</h1>
                    <p className="studio-description">
                        Feature releases, walkthrough videos, and workflow upgrades shipped in Ad Studio.
                    </p>
                </div>
                {YOUTUBE_CHANNEL.url && (
                    <a
                        href={YOUTUBE_CHANNEL.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="studio-button inline-flex items-center gap-1.5 shrink-0"
                    >
                        YouTube Channel
                        <ExternalLink size={14} aria-hidden="true" />
                    </a>
                )}
            </header>

            <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Filter updates">
                <FilterChip active={filter === 'all'} count={counts.all} onClick={() => setFilter('all')}>
                    All
                </FilterChip>
                <FilterChip
                    active={filter === 'video'}
                    count={counts.video}
                    onClick={() => setFilter('video')}
                >
                    <Video size={13} aria-hidden="true" />
                    With video
                </FilterChip>
                {RELEASE_CATEGORIES.map(({ key, label }) => (
                    <FilterChip
                        key={key}
                        active={filter === key}
                        count={counts[key]}
                        onClick={() => setFilter(key)}
                    >
                        {label}
                    </FilterChip>
                ))}
            </div>

            {months.length === 0 ? (
                <div className="studio-panel p-6 text-sm text-muted">
                    No updates match this filter yet.
                </div>
            ) : (
                <div className="space-y-8">
                    {months.map((group) => (
                        <section
                            key={group.month}
                            aria-labelledby={`month-${group.month}`}
                            className="space-y-4"
                        >
                            <h2
                                id={`month-${group.month}`}
                                className="studio-section-label mb-0"
                            >
                                {group.label}
                            </h2>
                            <div className="space-y-4">
                                {group.items.map((item) => (
                                    <ReleaseCard
                                        key={item.id}
                                        item={item}
                                        focused={targetId === item.id}
                                    />
                                ))}
                            </div>
                        </section>
                    ))}
                </div>
            )}
        </div>
    );
}
