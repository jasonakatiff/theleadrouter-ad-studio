import { useCallback, useEffect, useMemo, useState } from 'react';
import { useAuth } from '../../context/AuthContext';
import { selectHighlightReleases, selectReleasesForRole } from '../../content/releases';

const SEEN_EVENT = 'adstudio:whats-new-seen';
const STORAGE_PREFIX = 'adstudio:whats-new-seen:v1:';
const memorySeen = new Map();

function readSeenIds(key) {
    if (!key) return [];
    if (memorySeen.has(key)) return memorySeen.get(key);
    try {
        const raw = window.localStorage.getItem(key);
        if (!raw) return [];
        const parsed = JSON.parse(raw);
        return Array.isArray(parsed) ? parsed.filter((id) => typeof id === 'string') : [];
    } catch {
        return memorySeen.get(key) ?? [];
    }
}

function writeSeenIds(key, ids) {
    const unique = [...new Set(ids)];
    const serialized = JSON.stringify(unique);
    try {
        window.localStorage.setItem(key, serialized);
        if (window.localStorage.getItem(key) === serialized) {
            memorySeen.delete(key);
        } else {
            memorySeen.set(key, unique);
        }
    } catch {
        memorySeen.set(key, unique);
    }
}

export function clearWhatsNewMemoryCache() {
    memorySeen.clear();
}

export function resolveUserRole(user, hasRole) {
    if (!user) return 'viewer';
    if (user.is_superuser || (typeof hasRole === 'function' && hasRole('admin'))) return 'admin';
    if (typeof user.role === 'string' && user.role.trim()) return user.role.trim().toLowerCase();
    const roleNames = Array.isArray(user.roles)
        ? user.roles
              .map((entry) => (typeof entry === 'string' ? entry : entry?.name))
              .filter(Boolean)
              .map((name) => String(name).toLowerCase())
        : [];
    if (roleNames.includes('admin')) return 'admin';
    if (roleNames.includes('manager') || roleNames.includes('editor')) return 'editor';
    return 'viewer';
}

export function useWhatsNewUnread(options = {}) {
    const { user, hasRole } = useAuth();
    const role = options.role ?? resolveUserRole(user, hasRole);
    const scopeId = options.scopeKey ?? (user?.id ? `user-${user.id}` : user?.email || 'workspace');
    const storageKey = `${STORAGE_PREFIX}${scopeId}`;

    const releases = useMemo(
        () => (options.releases ? selectReleasesForRole(role, options.releases) : selectReleasesForRole(role)),
        [role, options.releases],
    );
    const highlights = useMemo(
        () => (options.releases ? selectHighlightReleases(role, options.releases) : selectHighlightReleases(role)),
        [role, options.releases],
    );

    const releaseIds = useMemo(() => releases.map((item) => item.id), [releases]);
    const highlightIds = useMemo(() => highlights.map((item) => item.id), [highlights]);
    const idsSignature = JSON.stringify(releaseIds);

    const [seenSet, setSeenSet] = useState(() => new Set(readSeenIds(storageKey)));

    const sync = useCallback(() => {
        setSeenSet(new Set(readSeenIds(storageKey)));
    }, [storageKey]);

    useEffect(() => {
        sync();
        const onStorage = (event) => {
            if (!event.key || event.key === storageKey) sync();
        };
        window.addEventListener(SEEN_EVENT, sync);
        window.addEventListener('storage', onStorage);
        return () => {
            window.removeEventListener(SEEN_EVENT, sync);
            window.removeEventListener('storage', onStorage);
        };
    }, [storageKey, sync]);

    const unreadReleaseIds = useMemo(
        () => releaseIds.filter((id) => !seenSet.has(id)),
        // eslint-disable-next-line react-hooks/exhaustive-deps
        [idsSignature, seenSet],
    );

    const unreadHighlights = useMemo(
        () => highlights.filter((item) => !seenSet.has(item.id)),
        [highlights, seenSet],
    );

    const markSeen = useCallback(
        (idsToMark = releaseIds) => {
            if (!storageKey || !Array.isArray(idsToMark) || idsToMark.length === 0) return;
            const merged = [...readSeenIds(storageKey), ...idsToMark];
            writeSeenIds(storageKey, merged);
            setSeenSet(new Set(merged));
            window.dispatchEvent(new Event(SEEN_EVENT));
        },
        [storageKey, releaseIds],
    );

    return {
        releases,
        highlights,
        unreadHighlights,
        unreadIds: unreadReleaseIds,
        unreadHighlightIds: highlightIds.filter((id) => !seenSet.has(id)),
        unread: unreadReleaseIds.length > 0,
        unreadCount: unreadReleaseIds.length,
        markSeen,
    };
}
