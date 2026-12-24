import { useEffect, useState } from 'react';
import { ArrowUpRight } from 'lucide-react';
import { loadKnowledgeHub } from '../lib/knowledgeHub';
import { safeExternalUrl } from '../utils/safeUrl';

export function KnowledgeHubTeaser() {
    const [posts, setPosts] = useState([]);
    useEffect(() => {
        const controller = new AbortController();
        loadKnowledgeHub(controller.signal)
            .then((data) => {
                if (!controller.signal.aborted && data?.available)
                    setPosts(data.posts.slice(0, 2));
            })
            .catch(() => {
                // The teaser is optional; the login form must never depend on it.
            });
        return () => controller.abort();
    }, []);
    if (!posts.length) return null;
    return (
        <section className="login-playbooks" aria-labelledby="login-playbooks-title">
            <p id="login-playbooks-title" className="studio-eyebrow">
                Latest playbooks
            </p>
            {posts.map((post) => (
                <a
                    key={post.slug}
                    href={safeExternalUrl(post.url) || undefined}
                    target="_blank"
                    rel="noopener noreferrer"
                >
                    <span>{post.title}</span>
                    <small>
                        {post.category} · {post.readTime}
                    </small>
                    <ArrowUpRight size={14} aria-hidden="true" />
                </a>
            ))}
        </section>
    );
}
