import React, { useEffect, useId, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { ExternalLink, Play, X } from 'lucide-react';
import { formatVideoTimestamp } from '../../components/videos/formatVideoTimestamp';
import { buildYouTubeWatchUrl } from '../../content/videos';
import { useWhatsNewUnread } from './useWhatsNewUnread';

const POPUP_ROUTES = new Set(['/']);

function isOverlaySuppressed() {
    if (typeof document === 'undefined') return false;
    if (document.documentElement.dataset.feedbackOpen === 'true') return true;
    return Boolean(document.querySelector('dialog[open]'));
}

export function WhatsNewPopup({ releasesOverride = null } = {}) {
    const { pathname } = useLocation();
    const { unreadHighlights, markSeen } = useWhatsNewUnread(
        releasesOverride ? { releases: releasesOverride } : undefined,
    );

    const [activeIndex, setActiveIndex] = useState(0);
    const [playingId, setPlayingId] = useState(null);
    const [playbackError, setPlaybackError] = useState(false);
    const [suppressed, setSuppressed] = useState(() => isOverlaySuppressed());
    const suppressedRef = useRef(suppressed);
    const videoRef = useRef(null);
    const announcedIdRef = useRef(null);
    const headingId = useId();

    const clampedIndex = unreadHighlights.length > 0 ? activeIndex % unreadHighlights.length : 0;
    const active = unreadHighlights[clampedIndex] ?? null;
    const isPlaying = Boolean(active?.video && playingId === active.id);
    const hiddenByRoute = !POPUP_ROUTES.has(pathname);
    const supportsAriaNotify =
        typeof document !== 'undefined' && typeof document.ariaNotify === 'function';
    const liveAnnouncement =
        !hiddenByRoute && !suppressed && active && !supportsAriaNotify
            ? `New feature release: ${active.title}. Actions available.`
            : '';

    useEffect(() => {
        const syncOverlay = () => {
            const nextSuppressed = isOverlaySuppressed();
            if (nextSuppressed !== suppressedRef.current) {
                suppressedRef.current = nextSuppressed;
                setSuppressed(nextSuppressed);
            }
            if (nextSuppressed) {
                videoRef.current?.pause();
            }
        };
        syncOverlay();
        window.addEventListener('adstudio:overlay-change', syncOverlay);

        let observer = null;
        if (typeof MutationObserver !== 'undefined' && document.body) {
            observer = new MutationObserver(syncOverlay);
            observer.observe(document.body, {
                subtree: true,
                childList: true,
                attributes: true,
                attributeFilter: ['open'],
            });
        }
        return () => {
            window.removeEventListener('adstudio:overlay-change', syncOverlay);
            observer?.disconnect();
        };
    }, []);

    useEffect(() => {
        if (isPlaying && !suppressed) {
            videoRef.current?.focus();
        }
    }, [isPlaying, suppressed]);

    useEffect(() => {
        if (hiddenByRoute || suppressed || !active || !supportsAriaNotify) return;
        if (announcedIdRef.current === active.id) return;
        announcedIdRef.current = active.id;
        document.ariaNotify(`New feature release: ${active.title}. Actions available.`, {
            priority: 'normal',
        });
    }, [active, hiddenByRoute, suppressed, supportsAriaNotify]);

    if (hiddenByRoute || suppressed || !active) {
        return (
            <div className="sr-only" aria-live="polite" aria-atomic="true">
                {liveAnnouncement}
            </div>
        );
    }

    const moreCount = unreadHighlights.length - 1;
    const releaseHref = `/whats-new#${active.id}`;
    const displayTitle = /^new:/i.test(active.title) ? active.title : `New: ${active.title}`;
    const actionablePrimaryLink =
        active.primaryLink && active.primaryLink.href.split(/[?#]/)[0] !== pathname
            ? active.primaryLink
            : null;

    const previewSrc = active.video?.thumbnailUrl || active.video?.posterUrl || '';
    const youtubeHref = active.video ? buildYouTubeWatchUrl(active.video) : null;
    const captionTrackSrc =
        active.video?.localCaptionsPath || (active.video?.id ? `/videos/${active.video.id}.vtt` : '');

    function handleDismiss() {
        videoRef.current?.pause();
        setPlayingId(null);
        markSeen();
        const mainTarget = document.getElementById('workspace-content');
        if (mainTarget && typeof mainTarget.focus === 'function') {
            mainTarget.focus();
        }
    }

    function handlePlay() {
        if (!active.video) return;
        setPlaybackError(false);
        setPlayingId(active.id);
    }

    function handleNext() {
        videoRef.current?.pause();
        setPlayingId(null);
        setPlaybackError(false);
        setActiveIndex((prev) => (prev + 1) % unreadHighlights.length);
    }

    return (
        <>
            <div className="sr-only" aria-live="polite" aria-atomic="true">
                {liveAnnouncement}
            </div>
            <aside
                aria-labelledby={headingId}
                data-testid="whats-new-popup"
                onKeyDown={(event) => {
                    if (event.key === 'Escape' && !(event.target instanceof HTMLVideoElement)) {
                        handleDismiss();
                    }
                }}
                className="fixed right-4 bottom-[4.5rem] z-30 w-[360px] max-w-[calc(100vw-2rem)] animate-slide-up-sm"
            >
                <div className="relative">
                    <button
                        type="button"
                        aria-label="Dismiss updates"
                        onClick={handleDismiss}
                        className="absolute -top-2.5 -right-2.5 z-10 flex h-7 w-7 min-h-[28px] min-w-[28px] items-center justify-center rounded-full border border-line bg-panel text-muted shadow-sm transition-colors hover:bg-subtle hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                    >
                        <X size={14} aria-hidden="true" />
                    </button>

                    <div className="overflow-hidden rounded-2xl border border-line bg-panel shadow-xl">
                        <div className="p-4">
                            <h2
                                id={headingId}
                                className="pr-3 text-sm font-semibold leading-snug text-foreground"
                            >
                                {displayTitle}
                            </h2>

                            {active.video && (
                                <div className="relative mt-3 aspect-video w-full overflow-hidden rounded-xl bg-black">
                                    {isPlaying ? (
                                        <>
                                            <video
                                                ref={videoRef}
                                                src={active.video.videoUrl}
                                                poster={previewSrc}
                                                width={640}
                                                height={360}
                                                controls
                                                autoPlay
                                                playsInline
                                                preload="metadata"
                                                onError={() => setPlaybackError(true)}
                                                className="h-full w-full bg-black object-contain"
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
                                                    className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-black/90 p-3 text-center"
                                                >
                                                    <p className="text-xs font-medium text-white">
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
                                                        {active.video.youtubeUrl && (
                                                            <a
                                                                href={active.video.youtubeUrl}
                                                                target="_blank"
                                                                rel="noopener noreferrer"
                                                                className="inline-flex items-center gap-1 text-xs font-medium text-white underline"
                                                            >
                                                                YouTube <ExternalLink size={12} />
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
                                            onClick={() => markSeen()}
                                            aria-label={`Watch on YouTube: ${active.video.title}`}
                                            className="group relative block h-full w-full text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand"
                                        >
                                            {previewSrc && (
                                                <img
                                                    src={previewSrc}
                                                    alt={active.video.title}
                                                    width={640}
                                                    height={360}
                                                    className="h-full w-full object-cover transition-transform duration-200 group-hover:scale-[1.02]"
                                                />
                                            )}
                                            <div className="absolute inset-0 bg-gradient-to-t from-black/60 via-black/15 to-transparent" />
                                            <span className="absolute inset-0 flex items-center justify-center">
                                                <span className="flex h-11 w-11 items-center justify-center rounded-full bg-black/75 text-white ring-1 ring-white/35 backdrop-blur-sm shadow-lg transition-colors group-hover:bg-brand">
                                                    <Play
                                                        size={18}
                                                        className="ml-0.5 fill-current"
                                                        aria-hidden="true"
                                                    />
                                                </span>
                                            </span>
                                            <span className="absolute bottom-2 left-2 inline-flex items-center gap-1 rounded-md bg-black/80 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                                                YouTube <ExternalLink size={10} aria-hidden="true" />
                                            </span>
                                            <span className="absolute bottom-2 right-2 rounded-md bg-black/80 px-1.5 py-0.5 text-[11px] font-medium tabular-nums text-white">
                                                {formatVideoTimestamp(active.video.durationSec)}
                                            </span>
                                        </a>
                                    ) : (
                                        <button
                                            type="button"
                                            onClick={handlePlay}
                                            aria-label={`Play video: ${active.video.title}`}
                                            className="group relative block h-full w-full text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand"
                                        >
                                            {previewSrc && (
                                                <img
                                                    src={previewSrc}
                                                    alt={active.video.title}
                                                    width={640}
                                                    height={360}
                                                    className="h-full w-full object-cover transition-transform duration-200 group-hover:scale-[1.02]"
                                                />
                                            )}
                                            <div className="absolute inset-0 bg-gradient-to-t from-black/60 via-black/15 to-transparent" />
                                            <span className="absolute inset-0 flex items-center justify-center">
                                                <span className="flex h-11 w-11 items-center justify-center rounded-full bg-black/75 text-white ring-1 ring-white/35 backdrop-blur-sm shadow-lg transition-colors group-hover:bg-brand">
                                                    <Play
                                                        size={18}
                                                        className="ml-0.5 fill-current"
                                                        aria-hidden="true"
                                                    />
                                                </span>
                                            </span>
                                            <span className="absolute bottom-2 right-2 rounded-md bg-black/80 px-1.5 py-0.5 text-[11px] font-medium tabular-nums text-white">
                                                {formatVideoTimestamp(active.video.durationSec)}
                                            </span>
                                        </button>
                                    )}
                                </div>
                            )}

                            <p className="mt-3 text-xs leading-relaxed text-secondary">
                                {active.description}
                                {moreCount > 0 && (
                                    <>
                                        {' '}
                                        <button
                                            type="button"
                                            onClick={handleNext}
                                            className="inline rounded font-medium text-secondary underline underline-offset-2 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                                        >
                                            {clampedIndex === 0
                                                ? `+${moreCount} more since your last update`
                                                : `Next update (${clampedIndex + 1}/${unreadHighlights.length})`}
                                        </button>
                                    </>
                                )}
                            </p>

                            <div className="mt-3 flex items-center justify-between gap-3">
                                <Link
                                    to={releaseHref}
                                    onClick={() => markSeen()}
                                    className="rounded text-xs font-medium text-secondary underline underline-offset-2 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                                >
                                    Release notes
                                </Link>
                                {youtubeHref && !isPlaying && (
                                    <button
                                        type="button"
                                        onClick={handlePlay}
                                        className="rounded text-xs font-medium text-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                                    >
                                        Play inline
                                    </button>
                                )}
                            </div>

                            {active.video && youtubeHref && !isPlaying ? (
                                <a
                                    href={youtubeHref}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    onClick={() => markSeen()}
                                    className="mt-2.5 inline-flex w-full items-center justify-center gap-1.5 rounded-xl bg-brand px-4 py-2 text-center text-xs font-semibold text-white transition-colors hover:bg-brand-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                                >
                                    Watch on YouTube
                                    <ExternalLink size={13} aria-hidden="true" />
                                </a>
                            ) : active.video && !isPlaying ? (
                                <button
                                    type="button"
                                    onClick={handlePlay}
                                    className="mt-2.5 block w-full rounded-xl bg-brand px-4 py-2 text-center text-xs font-semibold text-white transition-colors hover:bg-brand-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                                >
                                    Watch video
                                </button>
                            ) : actionablePrimaryLink ? (
                                <Link
                                    to={actionablePrimaryLink.href}
                                    onClick={() => markSeen()}
                                    className="mt-2.5 block w-full rounded-xl bg-brand px-4 py-2 text-center text-xs font-semibold text-white transition-colors hover:bg-brand-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                                >
                                    {actionablePrimaryLink.label}
                                </Link>
                            ) : (
                                <Link
                                    to={releaseHref}
                                    onClick={() => markSeen()}
                                    className="mt-2.5 block w-full rounded-xl bg-brand px-4 py-2 text-center text-xs font-semibold text-white transition-colors hover:bg-brand-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                                >
                                    View updates
                                </Link>
                            )}
                        </div>
                    </div>
                </div>
            </aside>
        </>
    );
}
