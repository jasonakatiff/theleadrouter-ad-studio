import { useEffect, useState } from 'react';
import { ArrowUpRight, GraduationCap } from 'lucide-react';
import { formatPublished, loadKnowledgeHub } from '../lib/knowledgeHub';
import { safeExternalUrl } from '../utils/safeUrl';

export default function KnowledgeHub() {
    const [hub, setHub] = useState(null),
        [topic, setTopic] = useState('all'),
        [error, setError] = useState(''),
        [revision, setRevision] = useState(0);
    useEffect(() => {
        const controller = new AbortController();
        loadKnowledgeHub(controller.signal)
            .then((data) => !controller.signal.aborted && setHub(data))
            .catch(
                (err) => !controller.signal.aborted && setError(err.message),
            );
        return () => controller.abort();
    }, [revision]);
    const posts = (hub?.posts || []).filter(
        (post) => topic === 'all' || post.categorySlug === topic,
    );
    const topics = [{ slug: 'all', label: 'All topics' }, ...(hub?.categories || [])];
    return (
        <div className="space-y-6">
            <header className="studio-page-header">
                <div>
                    <p className="studio-eyebrow">theLeadRouter Blog & Labs</p>
                    <h1 className="studio-heading">Knowledge Hub</h1>
                    <p className="studio-description">
                        Operator playbooks, creative tests and tracking guides
                        to sharpen your next campaign.
                    </p>
                </div>
            </header>
            {error && (
                <div role="alert" className="text-danger">
                    {error}
                    <button
                        type="button"
                        className="studio-button ml-3"
                        onClick={() => {
                            setError('');
                            setRevision((value) => value + 1);
                        }}
                    >
                        Retry
                    </button>
                </div>
            )}
            {!hub && !error && <p role="status">Loading playbooks…</p>}
            {hub && !hub.available && (
                <p className="studio-panel p-5 text-sm text-muted">
                    Playbooks are not available right now. Check back soon.
                </p>
            )}
            {hub?.available && (
                <>
                    <div
                        className="flex flex-wrap gap-2"
                        aria-label="Filter by topic"
                    >
                        {topics.map(({ slug, label }) => (
                            <button
                                key={slug}
                                type="button"
                                aria-pressed={topic === slug}
                                className={`studio-button ${topic === slug ? 'primary' : ''}`}
                                onClick={() => setTopic(slug)}
                            >
                                {label}
                            </button>
                        ))}
                    </div>
                    <div className="grid sm:grid-cols-2 xl:grid-cols-3 gap-4">
                        {posts.map((post) => (
                            <article
                                key={post.slug}
                                className="studio-panel overflow-hidden flex flex-col"
                            >
                                {post.imageUrl ? (
                                    <img
                                        src={post.imageUrl}
                                        alt=""
                                        loading="lazy"
                                        className="w-full aspect-[16/9] object-cover"
                                    />
                                ) : (
                                    <div className="w-full aspect-[16/9] grid place-items-center text-muted">
                                        <GraduationCap size={28} />
                                    </div>
                                )}
                                <div className="p-4 flex flex-col gap-2 flex-1">
                                    <p className="text-[11px] text-muted">
                                        {post.category} · {post.readTime} ·{' '}
                                        {formatPublished(post.publishedAt)}
                                    </p>
                                    <h2 className="font-semibold leading-snug">
                                        <a
                                            href={safeExternalUrl(post.url) || undefined}
                                            target="_blank"
                                            rel="noopener noreferrer"
                                            className="hover:underline"
                                        >
                                            {post.title}
                                        </a>
                                    </h2>
                                    <p className="text-sm text-muted flex-1">
                                        {post.excerpt}
                                    </p>
                                    <span className="text-xs text-brand-ink inline-flex items-center gap-1">
                                        Read playbook <ArrowUpRight size={13} />
                                    </span>
                                </div>
                            </article>
                        ))}
                    </div>
                </>
            )}
        </div>
    );
}
