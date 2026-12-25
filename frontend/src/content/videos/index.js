import channelMeta from './channel.json';
import { safeExternalUrl } from '../../utils/safeUrl';

const videoModules = import.meta.glob('./*.json', { eager: true });

const rawVideos = Object.entries(videoModules)
    .filter(([path]) => !path.endsWith('/channel.json'))
    .map(([, mod]) => mod?.default ?? mod)
    .filter((entry) => entry && typeof entry.id === 'string');

export const YOUTUBE_CHANNEL = {
    channelId: channelMeta?.channelId ?? null,
    title: channelMeta?.title || 'Ad Studio',
    handle: channelMeta?.handle ?? null,
    url: safeExternalUrl(channelMeta?.url) || null,
};

export function buildYouTubeWatchUrl(video, startSec = 0) {
    const base = safeExternalUrl(video?.youtubeUrl);
    if (!base) return null;
    const sec = Math.max(0, Math.floor(Number(startSec) || 0));
    if (sec <= 0) return base;
    try {
        const parsed = new URL(base);
        parsed.searchParams.set('t', `${sec}s`);
        return parsed.toString();
    } catch {
        return base;
    }
}

export const WELCOME_VIDEOS = rawVideos
    .filter((entry) => entry.series === 'onboarding')
    .sort((a, b) => (a.episode ?? 999) - (b.episode ?? 999) || a.id.localeCompare(b.id));

export const FEATURE_RELEASE_VIDEOS = rawVideos
    .filter((entry) => entry.series === 'feature')
    .sort(
        (a, b) =>
            String(b.recordedAt ?? '').localeCompare(String(a.recordedAt ?? '')) ||
            a.id.localeCompare(b.id),
    );

export const ALL_WALKTHROUGH_VIDEOS = [...WELCOME_VIDEOS, ...FEATURE_RELEASE_VIDEOS];

export const VIDEOS_BY_ID = Object.fromEntries(
    ALL_WALKTHROUGH_VIDEOS.map((entry) => [entry.id, entry]),
);
