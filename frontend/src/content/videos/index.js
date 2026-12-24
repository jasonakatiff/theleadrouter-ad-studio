const videoModules = import.meta.glob('./*.json', { eager: true });

const rawVideos = Object.values(videoModules)
    .map((mod) => mod?.default ?? mod)
    .filter((entry) => entry && typeof entry.id === 'string');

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
