import { VIDEOS_BY_ID } from '../videos';

const releaseModules = import.meta.glob('./*.json', { eager: true });

export const RELEASE_CATEGORIES = [
    { key: 'new', label: 'New' },
    { key: 'improved', label: 'Improved' },
    { key: 'fixed', label: 'Fixed' },
];

function hydrateRelease(raw) {
    const video = raw.videoId ? (VIDEOS_BY_ID[raw.videoId] ?? null) : null;
    return {
        ...raw,
        highlight: raw.highlight !== false,
        details: Array.isArray(raw.details) ? raw.details : [],
        audiences: Array.isArray(raw.audiences) && raw.audiences.length > 0 ? raw.audiences : ['admin', 'editor', 'viewer'],
        links: Array.isArray(raw.links) ? raw.links : [],
        video,
    };
}

export const ALL_RELEASES = Object.values(releaseModules)
    .map((mod) => mod?.default ?? mod)
    .filter((entry) => entry && typeof entry.id === 'string')
    .map(hydrateRelease)
    .sort(
        (a, b) =>
            String(b.date ?? '').localeCompare(String(a.date ?? '')) ||
            String(b.id ?? '').localeCompare(String(a.id ?? '')),
    );

export function selectReleasesForRole(role, releases = ALL_RELEASES) {
    const normalizedRole = typeof role === 'string' && role.trim() ? role.trim().toLowerCase() : 'viewer';
    return releases.filter((entry) => {
        const audiences = Array.isArray(entry.audiences) ? entry.audiences : ['admin', 'editor', 'viewer'];
        if (normalizedRole === 'admin') return true;
        return audiences.includes(normalizedRole);
    });
}

export function selectHighlightReleases(role, releases = ALL_RELEASES) {
    return selectReleasesForRole(role, releases).filter((entry) => entry.highlight !== false);
}

const MONTH_FORMATTER = new Intl.DateTimeFormat('en-US', {
    month: 'long',
    year: 'numeric',
    timeZone: 'UTC',
});

export function formatReleaseDate(isoDate) {
    if (!isoDate || !/^\d{4}-\d{2}-\d{2}$/.test(isoDate)) return '';
    return new Intl.DateTimeFormat('en-US', {
        month: 'short',
        day: 'numeric',
        timeZone: 'UTC',
    }).format(new Date(`${isoDate}T12:00:00Z`));
}

export function groupReleasesByMonth(releases) {
    const groups = new Map();
    for (const item of releases) {
        const monthKey = typeof item.date === 'string' && item.date.length >= 7 ? item.date.slice(0, 7) : 'recent';
        if (!groups.has(monthKey)) {
            const label =
                /^\d{4}-\d{2}$/.test(monthKey)
                    ? MONTH_FORMATTER.format(new Date(`${monthKey}-15T12:00:00Z`))
                    : 'Recent updates';
            groups.set(monthKey, { month: monthKey, label, items: [] });
        }
        groups.get(monthKey).items.push(item);
    }
    return Array.from(groups.values());
}
