import React, { useEffect, useId, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, ExternalLink, Play, X } from 'lucide-react';
import { WalkthroughVideoCard } from './WalkthroughVideoCard';
import { formatVideoTimestamp } from './formatVideoTimestamp';
import { YOUTUBE_CHANNEL, buildYouTubeWatchUrl } from '../../content/videos';

/**
 * Compact horizontal walkthrough strip for Setup Wizard and Workspace Dashboard.
 * Opens the full chapter-enabled player inside a native top-layer `<dialog>` modal.
 */
export function QuickStartVideoStrip({
    videos,
    heading = 'Quick-start walkthroughs',
    allVideosHref = '/help#walkthrough-videos',
}) {
    const [activeVideo, setActiveVideo] = useState(null);
    const dialogRef = useRef(null);
    const titleId = useId();

    useEffect(() => {
        const dialog = dialogRef.current;
        if (!dialog) return;
        if (activeVideo) {
            if (!dialog.open && typeof dialog.showModal === 'function') {
                dialog.showModal();
            }
        } else if (dialog.open && typeof dialog.close === 'function') {
            dialog.close();
        }
    }, [activeVideo]);

    // Fallback light-dismiss for browsers without native `<dialog closedby="any">`.
    useEffect(() => {
        const dialog = dialogRef.current;
        if (!dialog || !activeVideo) return;
        if (typeof HTMLDialogElement !== 'undefined' && 'closedBy' in HTMLDialogElement.prototype) {
            return;
        }
        const isOutside = (event) => {
            const rect = dialog.getBoundingClientRect();
            return (
                event.clientX < rect.left ||
                event.clientX > rect.right ||
                event.clientY < rect.top ||
                event.clientY > rect.bottom
            );
        };
        let pressedOutside = false;
        const onPointerDown = (event) => {
            pressedOutside = event.target === dialog && isOutside(event);
        };
        const onPointerUp = (event) => {
            if (pressedOutside && event.target === dialog && isOutside(event)) {
                dialog.close();
            }
            pressedOutside = false;
        };
        dialog.addEventListener('pointerdown', onPointerDown);
        dialog.addEventListener('pointerup', onPointerUp);
        return () => {
            dialog.removeEventListener('pointerdown', onPointerDown);
            dialog.removeEventListener('pointerup', onPointerUp);
        };
    }, [activeVideo]);

    if (!Array.isArray(videos) || videos.length === 0) return null;

    const gridCols =
        videos.length >= 3
            ? 'md:grid-cols-3'
            : videos.length === 2
              ? 'md:grid-cols-2'
              : '';

    return (
        <section aria-label={heading} className="space-y-3">
            <div className="flex items-center justify-between gap-2">
                <h2 className="studio-section-label mb-0">{heading}</h2>
                <div className="flex items-center gap-3">
                    {YOUTUBE_CHANNEL.url && (
                        <a
                            href={YOUTUBE_CHANNEL.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 text-xs font-medium text-secondary hover:text-foreground"
                        >
                            YouTube channel
                            <ExternalLink size={12} aria-hidden="true" />
                        </a>
                    )}
                    {allVideosHref && (
                        <Link
                            to={allVideosHref}
                            className="inline-flex items-center gap-1 text-xs font-medium text-brand-ink hover:underline"
                        >
                            Watch all videos
                            <ArrowRight size={13} aria-hidden="true" />
                        </Link>
                    )}
                </div>
            </div>

            <div className={`grid grid-cols-1 ${gridCols} gap-3`}>
                {videos.map((video) => {
                    const previewSrc = video.thumbnailUrl || video.posterUrl;
                    const durationLabel = formatVideoTimestamp(video.durationSec);
                    const youtubeHref = buildYouTubeWatchUrl(video);
                    const tileContent = (
                        <>
                            <div className="relative w-28 sm:w-32 aspect-video shrink-0 overflow-hidden rounded-lg bg-black">
                                <img
                                    src={previewSrc}
                                    alt=""
                                    width={320}
                                    height={180}
                                    loading="lazy"
                                    className="h-full w-full object-cover transition-transform duration-200 group-hover:scale-[1.03]"
                                />
                                <span className="absolute inset-0 flex items-center justify-center bg-black/20 transition-colors group-hover:bg-black/30">
                                    <span className="flex h-7 w-7 items-center justify-center rounded-full bg-black/75 text-white ring-1 ring-white/40 backdrop-blur-sm transition-transform duration-150 group-hover:scale-110 group-hover:bg-brand">
                                        <Play size={13} className="ml-0.5 fill-current" aria-hidden="true" />
                                    </span>
                                </span>
                                <span className="absolute bottom-1 right-1 rounded bg-black/80 px-1 py-0.5 text-[10px] font-medium tabular-nums text-white leading-none">
                                    {durationLabel}
                                </span>
                            </div>

                            <div className="min-w-0 flex-1">
                                <p className="text-xs font-semibold text-foreground line-clamp-2 group-hover:text-brand-ink leading-snug">
                                    {video.title}
                                </p>
                                <span className="mt-1.5 inline-flex items-center gap-1 text-[11px] font-medium text-brand-ink">
                                    {youtubeHref ? (
                                        <>
                                            YouTube · {durationLabel}
                                            <ExternalLink size={11} aria-hidden="true" />
                                        </>
                                    ) : (
                                        <>Watch · {durationLabel}</>
                                    )}
                                </span>
                            </div>
                        </>
                    );

                    if (youtubeHref) {
                        return (
                            <a
                                key={video.id}
                                href={youtubeHref}
                                target="_blank"
                                rel="noopener noreferrer"
                                data-video-slug={video.id}
                                aria-label={`Watch on YouTube: ${video.title} (${durationLabel})`}
                                className="group flex items-center gap-3 rounded-xl border border-line bg-panel p-2.5 text-left transition-colors hover:border-brand-line hover:bg-subtle focus:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                            >
                                {tileContent}
                            </a>
                        );
                    }

                    return (
                        <button
                            key={video.id}
                            type="button"
                            onClick={() => setActiveVideo(video)}
                            data-video-slug={video.id}
                            aria-label={`Play quick-start walkthrough: ${video.title} (${durationLabel})`}
                            className="group flex items-center gap-3 rounded-xl border border-line bg-panel p-2.5 text-left transition-colors hover:border-brand-line hover:bg-subtle focus:outline-none focus-visible:ring-2 focus-visible:ring-brand"
                        >
                            {tileContent}
                        </button>
                    );
                })}
            </div>

            <dialog
                ref={dialogRef}
                aria-labelledby={titleId}
                {...{ closedby: 'any' }}
                onClose={() => {
                    if (dialogRef.current) dialogRef.current.returnValue = '';
                    setActiveVideo(null);
                }}
                className="w-[min(920px,94vw)] max-h-[92vh] overflow-y-auto rounded-2xl border border-line bg-panel p-0 text-foreground shadow-xl backdrop:bg-black/60 backdrop:backdrop-blur-sm"
            >
                {activeVideo && (
                    <div>
                        <div className="flex items-center justify-between gap-3 border-b border-line px-5 py-3.5">
                            <h1 id={titleId} className="text-sm sm:text-base font-semibold text-foreground truncate">
                                {activeVideo.title}
                            </h1>
                            <div className="flex items-center gap-3 shrink-0">
                                {allVideosHref && (
                                    <Link
                                        to={allVideosHref}
                                        onClick={() => setActiveVideo(null)}
                                        className="text-xs font-medium text-brand-ink hover:underline whitespace-nowrap"
                                    >
                                        All videos
                                    </Link>
                                )}
                                <form method="dialog">
                                    <button
                                        type="submit"
                                        autoFocus
                                        aria-label="Close video walkthrough"
                                        className="rounded-lg p-1.5 text-muted hover:bg-inset hover:text-foreground"
                                    >
                                        <X size={18} />
                                    </button>
                                </form>
                            </div>
                        </div>
                        <div className="p-4">
                            <WalkthroughVideoCard
                                key={activeVideo.id}
                                video={activeVideo}
                                compact
                                initialSeekSec={0}
                            />
                        </div>
                    </div>
                )}
            </dialog>
        </section>
    );
}
