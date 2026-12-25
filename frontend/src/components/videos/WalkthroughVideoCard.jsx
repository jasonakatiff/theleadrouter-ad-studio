import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronDown, ExternalLink, Play } from 'lucide-react';
import { formatVideoTimestamp } from './formatVideoTimestamp';
import { buildYouTubeWatchUrl } from '../../content/videos';

const TOPIC_LABELS = {
    onboarding: 'Welcome Walkthrough',
    setup: 'First-Run Setup',
    creatives: 'Creative Building',
    campaigns: 'Campaign Delivery',
    analytics: 'Creative Analytics',
    agents: 'AI Agent Controls',
};

function resolveChapterIndexForTime(chapters, currentSec) {
    let matched = null;
    for (let i = 0; i < chapters.length; i++) {
        if (currentSec >= chapters[i].timeSec) matched = i;
        else break;
    }
    return matched;
}

export function WalkthroughVideoCard({
    video,
    docsHref,
    compact = false,
    initialSeekSec = null,
}) {
    const chapters = useMemo(
        () => (Array.isArray(video?.chapters) ? video.chapters : []),
        [video?.chapters],
    );
    const useCases = Array.isArray(video?.useCases) ? video.useCases : [];
    const [activated, setActivated] = useState(initialSeekSec !== null);
    const [showContext, setShowContext] = useState(false);
    const [activeChapterIdx, setActiveChapterIdx] = useState(
        initialSeekSec !== null ? resolveChapterIndexForTime(chapters, initialSeekSec) : null,
    );
    const [playbackError, setPlaybackError] = useState(false);
    const [seekNonce, setSeekNonce] = useState(initialSeekSec !== null ? 1 : 0);
    const videoRef = useRef(null);
    const pendingSeekRef = useRef(initialSeekSec);

    const seekAndPlay = useCallback(
        (seconds) => {
            const el = videoRef.current;
            if (!el) return;
            el.currentTime = seconds;
            setActiveChapterIdx(resolveChapterIndexForTime(chapters, seconds));
            const playPromise = el.play();
            if (playPromise && typeof playPromise.catch === 'function') {
                playPromise.catch(() => {
                    // Browser autoplay policy may require direct interaction with native controls.
                });
            }
        },
        [chapters],
    );

    useEffect(() => {
        if (initialSeekSec === null) return;
        pendingSeekRef.current = initialSeekSec;
        setPlaybackError(false);
        setActivated(true);
        setSeekNonce((n) => n + 1);
    }, [initialSeekSec]);

    useEffect(() => {
        if (!activated || pendingSeekRef.current === null) return;
        const el = videoRef.current;
        if (!el) return;

        const flushPendingSeek = () => {
            if (pendingSeekRef.current === null) return;
            const targetSec = pendingSeekRef.current;
            pendingSeekRef.current = null;
            seekAndPlay(targetSec);
        };

        if (el.readyState >= 1) {
            flushPendingSeek();
            return;
        }

        el.addEventListener('loadedmetadata', flushPendingSeek, { once: true });
        return () => el.removeEventListener('loadedmetadata', flushPendingSeek);
    }, [activated, seekNonce, seekAndPlay]);

    function handlePlayClick() {
        setPlaybackError(false);
        setActivated(true);
    }

    function handleChapterClick(timeSec, idx) {
        setPlaybackError(false);
        setActiveChapterIdx(idx);
        pendingSeekRef.current = timeSec;
        setActivated(true);
        setSeekNonce((n) => n + 1);
    }

    function handleTimeUpdate() {
        const el = videoRef.current;
        if (!el || chapters.length === 0) return;
        const idx = resolveChapterIndexForTime(chapters, el.currentTime);
        if (idx !== activeChapterIdx) setActiveChapterIdx(idx);
    }

    const previewSrc = video.thumbnailUrl || video.posterUrl;
    const youtubeHref = buildYouTubeWatchUrl(video);
    const captionTrackSrc = video.localCaptionsPath || `/videos/${video.id}.vtt`;
    const badgeLabel =
        video.series === 'feature'
            ? 'Feature Release'
            : TOPIC_LABELS[video.topic] || 'Welcome Walkthrough';
    const hasWhyWhere = Boolean(video.whyUseIt || video.whereToUseIt || useCases.length > 0);

    return (
        <article
            data-video-slug={video.id}
            className="studio-panel overflow-hidden"
        >
            <div className="relative aspect-video w-full bg-black overflow-hidden">
                {activated ? (
                    <>
                        <video
                            ref={videoRef}
                            src={video.videoUrl}
                            poster={previewSrc}
                            width={1280}
                            height={720}
                            loading={initialSeekSec === null ? 'lazy' : undefined}
                            controls
                            autoPlay
                            playsInline
                            preload="metadata"
                            onTimeUpdate={handleTimeUpdate}
                            onSeeked={handleTimeUpdate}
                            onError={() => setPlaybackError(true)}
                            className="h-full w-full object-contain bg-black"
                        >
                            {captionTrackSrc && (
                                <track
                                    kind="captions"
                                    src={captionTrackSrc}
                                    srcLang="en"
                                    label="English"
                                    default
                                />
                            )}
                        </video>
                        {playbackError && (
                            <div
                                role="alert"
                                className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-black/90 p-4 text-center"
                            >
                                <p className="text-sm font-medium text-white">
                                    Unable to play video right now.
                                </p>
                                <div className="flex items-center gap-3">
                                    <button
                                        type="button"
                                        onClick={() => {
                                            setPlaybackError(false);
                                            videoRef.current?.load();
                                        }}
                                        className="studio-button primary text-xs"
                                    >
                                        Retry
                                    </button>
                                    {video.youtubeUrl && (
                                        <a
                                            href={video.youtubeUrl}
                                            target="_blank"
                                            rel="noopener noreferrer"
                                            className="inline-flex items-center gap-1 text-xs font-medium text-white underline"
                                        >
                                            Watch on YouTube <ExternalLink size={12} />
                                        </a>
                                    )}
                                </div>
                            </div>
                        )}
                    </>
                ) : youtubeHref ? (
                    <a
                        href={youtubeHref}
                        target="_blank"
                        rel="noopener noreferrer"
                        aria-label={`Watch on YouTube: ${video.title}`}
                        className="group relative block h-full w-full text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                    >
                        <img
                            src={previewSrc}
                            alt={`${video.title} walkthrough thumbnail`}
                            width={1280}
                            height={720}
                            loading="lazy"
                            className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-[1.01]"
                        />
                        <div className="absolute inset-0 bg-gradient-to-t from-black/55 via-black/15 to-transparent" />
                        <span className="absolute inset-0 flex items-center justify-center">
                            <span className="flex h-14 w-14 items-center justify-center rounded-full bg-black/75 text-white ring-1 ring-white/35 backdrop-blur-md shadow-lg transition-transform duration-200 group-hover:scale-105 group-hover:bg-brand">
                                <Play size={22} className="ml-0.5 fill-current" aria-hidden="true" />
                            </span>
                        </span>
                        <span className="absolute bottom-3 left-3 inline-flex items-center gap-1 rounded-md bg-black/80 px-2 py-0.5 text-[11px] font-semibold text-white">
                            Watch on YouTube <ExternalLink size={11} aria-hidden="true" />
                        </span>
                        <span className="absolute bottom-3 right-3 rounded-md bg-black/80 px-2 py-0.5 text-xs font-medium tabular-nums text-white">
                            {formatVideoTimestamp(video.durationSec)}
                        </span>
                    </a>
                ) : (
                    <button
                        type="button"
                        onClick={handlePlayClick}
                        aria-label={`Play walkthrough video: ${video.title}`}
                        className="group relative block h-full w-full text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                    >
                        <img
                            src={previewSrc}
                            alt={`${video.title} walkthrough thumbnail`}
                            width={1280}
                            height={720}
                            loading="lazy"
                            className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-[1.01]"
                        />
                        <div className="absolute inset-0 bg-gradient-to-t from-black/55 via-black/15 to-transparent" />
                        <span className="absolute inset-0 flex items-center justify-center">
                            <span className="flex h-14 w-14 items-center justify-center rounded-full bg-black/75 text-white ring-1 ring-white/35 backdrop-blur-md shadow-lg transition-transform duration-200 group-hover:scale-105 group-hover:bg-brand">
                                <Play size={22} className="ml-0.5 fill-current" aria-hidden="true" />
                            </span>
                        </span>
                        <span className="absolute bottom-3 right-3 rounded-md bg-black/80 px-2 py-0.5 text-xs font-medium tabular-nums text-white">
                            {formatVideoTimestamp(video.durationSec)}
                        </span>
                    </button>
                )}
            </div>

            <div className={compact ? 'p-4 space-y-3' : 'p-5 space-y-3.5'}>
                <div>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2 min-w-0">
                            <span className="inline-flex items-center rounded-full bg-brand-soft border border-brand-line px-2.5 py-0.5 text-[11px] font-medium text-brand-ink">
                                {badgeLabel}
                            </span>
                            <h3 className={`font-semibold text-foreground ${compact ? 'text-sm' : 'text-base'}`}>
                                {video.title}
                            </h3>
                        </div>
                        <span className="text-xs tabular-nums text-muted">
                            {formatVideoTimestamp(video.durationSec)}
                        </span>
                    </div>
                    <p className="mt-1.5 text-sm leading-relaxed text-secondary">
                        {video.summary}
                    </p>
                </div>

                {chapters.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5" aria-label="Video chapters">
                        {chapters.map((chapter, idx) => {
                            const isActive = activeChapterIdx === idx;
                            const chapterYoutubeHref = !activated ? buildYouTubeWatchUrl(video, chapter.timeSec) : null;
                            if (chapterYoutubeHref) {
                                return (
                                    <a
                                        key={`${chapter.timeSec}-${chapter.label}`}
                                        href={chapterYoutubeHref}
                                        target="_blank"
                                        rel="noopener noreferrer"
                                        className="inline-flex items-center gap-1.5 rounded-md border border-line bg-subtle px-2.5 py-1 text-xs text-secondary transition-colors hover:border-brand-line hover:text-foreground"
                                    >
                                        <span className="font-mono text-[11px] opacity-80">
                                            {formatVideoTimestamp(chapter.timeSec)}
                                        </span>
                                        <span>{chapter.label}</span>
                                    </a>
                                );
                            }
                            return (
                                <button
                                    key={`${chapter.timeSec}-${chapter.label}`}
                                    type="button"
                                    aria-current={isActive ? 'true' : undefined}
                                    onClick={() => handleChapterClick(chapter.timeSec, idx)}
                                    className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs transition-colors ${
                                        isActive
                                            ? 'bg-brand-soft text-brand-ink border-brand-line font-medium'
                                            : 'bg-subtle text-secondary border-line hover:border-brand-line hover:text-foreground'
                                    }`}
                                >
                                    <span className="font-mono text-[11px] opacity-80">
                                        {formatVideoTimestamp(chapter.timeSec)}
                                    </span>
                                    <span>{chapter.label}</span>
                                </button>
                            );
                        })}
                    </div>
                )}

                {(hasWhyWhere || docsHref || video.youtubeUrl) && (
                    <div className="flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-line">
                        <div className="flex flex-wrap items-center gap-4">
                            {hasWhyWhere && (
                                <button
                                    type="button"
                                    onClick={() => setShowContext((v) => !v)}
                                    aria-expanded={showContext}
                                    className="inline-flex items-center gap-1 text-xs font-medium text-brand-ink hover:underline"
                                >
                                    {showContext ? 'Hide why & where to use' : 'Why & where to use'}
                                    <ChevronDown
                                        size={14}
                                        className={`transition-transform ${showContext ? 'rotate-180' : ''}`}
                                        aria-hidden="true"
                                    />
                                </button>
                            )}
                            {docsHref && (
                                <Link
                                    to={docsHref}
                                    className="inline-flex items-center gap-1 text-xs font-medium text-secondary hover:text-foreground underline"
                                >
                                    Read the guide
                                </Link>
                            )}
                        </div>

                        {youtubeHref && (
                            <div className="flex items-center gap-3">
                                {!activated && (
                                    <button
                                        type="button"
                                        onClick={handlePlayClick}
                                        className="text-xs font-medium text-muted hover:text-foreground"
                                    >
                                        Play inline
                                    </button>
                                )}
                                <a
                                    href={youtubeHref}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="inline-flex items-center gap-1.5 text-xs font-medium text-brand-ink hover:underline"
                                >
                                    Watch on YouTube <ExternalLink size={12} aria-hidden="true" />
                                </a>
                            </div>
                        )}
                    </div>
                )}

                {showContext && hasWhyWhere && (
                    <div className="rounded-lg bg-subtle border border-line p-3.5 text-xs text-secondary space-y-2.5">
                        {video.whyUseIt && (
                            <div>
                                <span className="font-semibold text-foreground">Why use it: </span>
                                <span>{video.whyUseIt}</span>
                            </div>
                        )}
                        {video.whereToUseIt && (
                            <div>
                                <span className="font-semibold text-foreground">Where to find it: </span>
                                <span>{video.whereToUseIt}</span>
                            </div>
                        )}
                        {useCases.length > 0 && (
                            <div>
                                <div className="font-semibold text-foreground mb-1">Common use cases:</div>
                                <ul className="space-y-1">
                                    {useCases.map((useCase) => (
                                        <li key={useCase} className="flex gap-2 leading-relaxed">
                                            <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-current opacity-60" />
                                            <span>{useCase}</span>
                                        </li>
                                    ))}
                                </ul>
                            </div>
                        )}
                    </div>
                )}
            </div>
        </article>
    );
}
