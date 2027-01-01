import hashlib
from datetime import timedelta

from sqlalchemy import delete, text
from sqlalchemy.orm import Session

from app.delivery.budget import now_utc
from app.delivery.models import ProviderCache


class PartialResult:
    """Marks a provider payload as incomplete so cached_metadata will not cache it."""

    def __init__(self, payload):
        self.payload = payload


def _token_suffix(access_token):
    return ":" + hashlib.sha256((access_token or "").encode()).hexdigest()[:16]


def invalidate_metadata_pattern(pattern, access_token, engine):
    full_pattern = pattern + _token_suffix(access_token)
    with Session(engine) as write_db, write_db.begin():
        write_db.execute(
            delete(ProviderCache).where(ProviderCache.key.like(full_pattern))
        )


def cached_metadata(key, access_token, engine, load, force_refresh=False):
    from app.delivery.queue import get_settings

    key += _token_suffix(access_token)
    with Session(engine) as read_db, read_db.begin():
        lifetime = get_settings(read_db).metadata_cache_hours
        if not force_refresh:
            cached = read_db.get(ProviderCache, key)
            if cached and now_utc() < cached.fetched_at + timedelta(hours=lifetime):
                return cached.payload

    # Execute provider I/O outside any DB transaction/lock so slow upstream calls
    # never hold connections from the pool.
    result = load()
    if isinstance(result, PartialResult):
        return result.payload

    with Session(engine) as write_db, write_db.begin():
        write_db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 195558005))"),
            {"key": key},
        )
        write_db.merge(ProviderCache(key=key, payload=result, fetched_at=now_utc()))
    return result
