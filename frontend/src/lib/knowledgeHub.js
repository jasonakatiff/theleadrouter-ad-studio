import { API_BASE } from './platformApi';

export async function loadKnowledgeHub(signal) {
    const response = await fetch(`${API_BASE}/help/knowledge-hub`, { signal });
    if (!response.ok) throw new Error('Playbooks could not be loaded.');
    const { data } = await response.json();
    return data;
}

export function formatPublished(ymd) {
    const [y, m, d] = String(ymd).split('-').map(Number);
    if (!y) return '';
    return new Intl.DateTimeFormat('en-US', {
        month: 'short',
        day: 'numeric',
        year: 'numeric',
        timeZone: 'UTC',
    }).format(new Date(Date.UTC(y, (m || 1) - 1, d || 1, 12)));
}
