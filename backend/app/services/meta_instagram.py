"""Meta Page and Ad Account Instagram discovery and Page-Backed IG resolution."""

from __future__ import annotations

import os
from collections.abc import Mapping

from facebook_business.exceptions import FacebookRequestError

EXPECTED_CAPABILITY_ERROR_CODES = frozenset({3, 10, 100, 190})
RATE_LIMIT_ERROR_CODES = frozenset({4, 17, 32, 613, 80000, 80003, 80004, 80014})


def _is_usable_engine(engine):
    return engine is not None and not hasattr(engine, "assert_called")


def _as_mapping_dict(value):
    if isinstance(value, Mapping):
        return dict(value)
    return None


def _is_expected_meta_capability_error(exc):
    if not isinstance(exc, FacebookRequestError):
        return False
    status = exc.http_status()
    code = exc.api_error_code()
    body = exc.body() if callable(getattr(exc, "body", None)) else None
    is_transient = bool(
        isinstance(body, Mapping)
        and isinstance(body.get("error"), Mapping)
        and body["error"].get("is_transient")
    )
    if is_transient or code in RATE_LIMIT_ERROR_CODES:
        return False
    if status in {401, 403}:
        return True
    if status == 400:
        return code in EXPECTED_CAPABILITY_ERROR_CODES or (
            isinstance(code, int) and 200 <= code <= 299
        )
    return False


def _is_instagram_identity_rejection(exc):
    if exc.http_status() != 400 or exc.api_error_code() != 100:
        return False
    body = exc.body() if callable(getattr(exc, "body", None)) else None
    err = body.get("error") if isinstance(body, Mapping) else None
    if isinstance(err, Mapping) and err.get("is_transient"):
        return False
    parts = [
        str(exc.api_error_message() or ""),
        str(err.get("message") or "") if isinstance(err, Mapping) else "",
        str(err.get("error_user_msg") or "") if isinstance(err, Mapping) else "",
        str(err.get("error_user_title") or "") if isinstance(err, Mapping) else "",
    ]
    haystack = " ".join(parts).casefold()
    return any(
        needle in haystack for needle in ("instagram", "page_backed", "pbia")
    )


def _has_linked_ig_id(data):
    if not isinstance(data, Mapping):
        return False
    for field_name in ("connected_instagram_account", "instagram_business_account"):
        linked = _as_mapping_dict(data.get(field_name))
        if linked and str(linked.get("id") or "").strip():
            return True
    return False


def _build_page_api(service, page_token, normalized_account_id):
    from app.delivery.budget import create_api

    parent_api = getattr(service, "api", None)
    session = getattr(parent_api, "_session", None)
    app_id = (
        getattr(service, "app_id", None)
        or getattr(session, "app_id", None)
        or os.getenv("FACEBOOK_APP_ID")
        or os.getenv("VITE_FACEBOOK_APP_ID")
    )
    app_secret = (
        getattr(service, "app_secret", None)
        or getattr(session, "app_secret", None)
        or os.getenv("FACEBOOK_APP_SECRET")
        or os.getenv("VITE_FACEBOOK_APP_SECRET")
    )
    lane = getattr(parent_api, "_budget_lane", "interactive")
    budget = getattr(parent_api, "_request_budget", None)
    page_api = create_api(
        access_token=page_token,
        app_id=app_id,
        app_secret=app_secret,
        lane=lane,
        budget=budget,
    )
    page_api._budget_account_id = normalized_account_id
    return page_api


def fetch_page_instagram_candidates(
    api,
    target_page_id,
    *,
    page_cls,
    collect_cursor,
    use_page_token_edges=False,
):
    from app.delivery.budget import RequestDeferred

    page_obj = page_cls(target_page_id, api=api)
    candidates = []
    page_backed = []
    page_name = ""
    page_token = None
    any_succeeded = False
    first_error = None
    has_transient_error = False

    def record_error(exc):
        nonlocal first_error, has_transient_error
        if first_error is None:
            first_error = exc
        if not _is_expected_meta_capability_error(exc):
            has_transient_error = True

    combined_fields = [
        "id",
        "name",
        "connected_instagram_account{id,username,name}",
        "instagram_business_account{id,username,name}",
    ]
    if not use_page_token_edges:
        combined_fields.insert(2, "access_token")

    combined_ok = False
    try:
        combined = dict(page_obj.api_get(fields=combined_fields))
        if any(
            key in combined
            for key in (
                "id",
                "name",
                "access_token",
                "connected_instagram_account",
                "instagram_business_account",
            )
        ):
            combined_ok = True
            any_succeeded = True
            raw_name = combined.get("name")
            if isinstance(raw_name, str) and raw_name.strip():
                page_name = raw_name.strip()
            raw_token = combined.get("access_token")
            if isinstance(raw_token, str) and raw_token.strip():
                page_token = raw_token.strip()
            for field_name in (
                "connected_instagram_account",
                "instagram_business_account",
            ):
                linked = _as_mapping_dict(combined.get(field_name))
                if linked is not None:
                    candidates.append(linked)
    except RequestDeferred:
        raise
    except Exception:
        combined_ok = False

    if not combined_ok:
        for field_name in (
            "connected_instagram_account",
            "instagram_business_account",
        ):
            data = None
            last_exc = None
            for field_spec in (
                f"{field_name}{{id,username,name}}",
                f"{field_name}{{id,username}}",
                field_name,
            ):
                try:
                    data = dict(page_obj.api_get(fields=[field_spec]))
                    any_succeeded = True
                    last_exc = None
                    break
                except RequestDeferred:
                    raise
                except Exception as exc:
                    last_exc = exc
            if last_exc is not None:
                record_error(last_exc)
            linked = (
                _as_mapping_dict(data.get(field_name))
                if isinstance(data, Mapping)
                else None
            )
            if linked is not None:
                candidates.append(linked)

        if not use_page_token_edges and not page_token:
            try:
                token_data = dict(page_obj.api_get(fields=["access_token"]))
                raw_token = token_data.get("access_token")
                if isinstance(raw_token, str) and raw_token.strip():
                    page_token = raw_token.strip()
            except RequestDeferred:
                raise
            except Exception as exc:
                record_error(exc)
                page_token = None

    if use_page_token_edges:
        try:
            page_igs = collect_cursor(
                page_obj.get_instagram_accounts(
                    fields=["id", "username"],
                    params={"limit": 200, "summary": False},
                ),
                allow_partial=True,
            )
            any_succeeded = True
            candidates.extend(page_igs)
        except RequestDeferred:
            raise
        except Exception as exc:
            record_error(exc)

        if hasattr(page_obj, "get_page_backed_instagram_accounts"):
            try:
                pbia_igs = collect_cursor(
                    page_obj.get_page_backed_instagram_accounts(
                        fields=["id", "username"],
                        params={"limit": 200, "summary": False},
                    ),
                    allow_partial=True,
                )
                any_succeeded = True
                page_backed.extend(pbia_igs)
            except RequestDeferred:
                raise
            except Exception as exc:
                record_error(exc)

    return (
        candidates,
        page_backed,
        page_name,
        page_token,
        any_succeeded,
        first_error,
        has_transient_error,
    )


def discover_instagram_accounts(
    service,
    ad_account_id,
    *,
    page_id=None,
    force_refresh=False,
    page_cls,
    validate_account_id,
    validate_object_id,
):
    if not service.api:
        service.initialize()
    normalized_account_id = validate_account_id(ad_account_id)
    normalized_page_id = (
        validate_object_id(page_id, "Facebook page ID") if page_id else None
    )

    engine = getattr(getattr(service.api, "_request_budget", None), "engine", None)
    if force_refresh and normalized_page_id and _is_usable_engine(engine):
        from app.delivery.cache import invalidate_metadata_pattern

        try:
            invalidate_metadata_pattern(
                f"page_backed_ig:v2:%:{normalized_page_id}",
                service.access_token,
                engine,
            )
        except Exception:
            pass

    def load():
        from app.delivery.budget import RequestDeferred

        account = service._get_account(normalized_account_id)
        merged = {}
        any_succeeded = False
        primary_error = None
        has_transient_error = False
        partial_state = {"partial": False}

        def add_accounts(
            raw_items,
            *,
            from_page=False,
            page_backed=False,
            fallback_name="",
        ):
            added = False
            for raw in raw_items:
                if not raw:
                    continue
                item = dict(raw) if isinstance(raw, Mapping) else raw
                if not isinstance(item, dict):
                    continue
                ig_id = str(item.get("id") or "").strip()
                if not ig_id:
                    continue
                added = True
                username = str(item.get("username") or "").strip().lstrip("@")
                name = str(item.get("name") or "").strip()
                existing = merged.get(ig_id)
                if existing is None:
                    entry = {
                        "id": ig_id,
                        "username": username,
                        "name": name or username or fallback_name or ig_id,
                        "is_page_account": from_page,
                    }
                    if page_backed:
                        entry["is_page_backed"] = True
                    merged[ig_id] = entry
                else:
                    if from_page:
                        existing["is_page_account"] = True
                    if from_page and not page_backed and existing.get("is_page_backed"):
                        existing.pop("is_page_backed", None)
                    elif page_backed and not existing.get("is_page_account"):
                        existing["is_page_backed"] = True
                    if not existing["username"] and username:
                        existing["username"] = username
                    if (not existing["name"] or existing["name"] == ig_id) and (
                        name or username or fallback_name
                    ):
                        existing["name"] = name or username or fallback_name
            return added

        if normalized_page_id:
            (
                page_candidates,
                _unused_pbia,
                page_name,
                page_token,
                page_ok,
                page_err,
                page_transient,
            ) = fetch_page_instagram_candidates(
                service.api,
                normalized_page_id,
                page_cls=page_cls,
                collect_cursor=service._collect_cursor,
                use_page_token_edges=False,
            )
            if page_ok:
                any_succeeded = True
            if page_err is not None and primary_error is None:
                primary_error = page_err
            if page_transient:
                has_transient_error = True
            found_real_page_ig = add_accounts(page_candidates, from_page=True)
            if not found_real_page_ig and page_token:
                page_api = _build_page_api(service, page_token, normalized_account_id)
                (
                    token_candidates,
                    token_pbia,
                    token_page_name,
                    _ignored_token,
                    token_ok,
                    token_err,
                    token_transient,
                ) = fetch_page_instagram_candidates(
                    page_api,
                    normalized_page_id,
                    page_cls=page_cls,
                    collect_cursor=service._collect_cursor,
                    use_page_token_edges=True,
                )
                if token_ok:
                    any_succeeded = True
                if token_err is not None and primary_error is None:
                    primary_error = token_err
                if token_transient:
                    has_transient_error = True
                resolved_page_name = page_name or token_page_name
                add_accounts(
                    token_candidates,
                    from_page=True,
                    fallback_name=resolved_page_name,
                )
                add_accounts(
                    token_pbia,
                    from_page=True,
                    page_backed=True,
                    fallback_name=resolved_page_name,
                )

        for loader in (
            lambda: account.get_connected_instagram_accounts(
                fields=["id", "username"],
                params={"limit": 200, "summary": False},
            ),
            lambda: account.get_instagram_accounts(
                fields=["id", "username"],
                params={"limit": 200, "summary": False},
            ),
        ):
            try:
                add_accounts(
                    service._collect_cursor(
                        loader(),
                        allow_partial=True,
                        partial_flag=partial_state,
                    ),
                    from_page=False,
                )
                any_succeeded = True
            except RequestDeferred:
                raise
            except Exception as exc:
                if primary_error is None:
                    primary_error = exc
                if not _is_expected_meta_capability_error(exc):
                    has_transient_error = True

        if not any_succeeded and primary_error is not None:
            raise primary_error

        result = sorted(
            merged.values(),
            key=lambda item: (
                not item.get("is_page_account", False),
                bool(item.get("is_page_backed", False)),
                (
                    item.get("username")
                    or item.get("name")
                    or item.get("id")
                    or ""
                ).casefold(),
            ),
        )
        if partial_state["partial"] or has_transient_error:
            from app.delivery.cache import PartialResult

            return PartialResult(result)
        return result

    if _is_usable_engine(engine):
        from app.delivery import config
        from app.delivery.cache import cached_metadata

        cache_key = (
            "instagram_accounts:v3:"
            + config.GRAPH_VERSION
            + ":"
            + normalized_account_id
            + ":"
            + (normalized_page_id or "all")
        )
        return cached_metadata(
            cache_key,
            service.access_token,
            engine,
            load,
            force_refresh=force_refresh,
        )
    direct = load()
    from app.delivery.cache import PartialResult

    return direct.payload if isinstance(direct, PartialResult) else direct


def _raise_transient_lookup_error(exc):
    from app.delivery.errors import PostingError

    raise PostingError(
        "META_IG_LOOKUP_TRANSIENT",
        "Temporary Meta error while resolving the Facebook Page's Instagram identity. Retrying automatically.",
        safe_to_retry=True,
        automatic=True,
        retry_allowed=True,
    ) from exc


def resolve_page_backed_instagram_id(
    service,
    page_id,
    ad_account_id=None,
    *,
    page_cls,
):
    raw_page = str(page_id or "").strip()
    api = getattr(service, "api", None)
    if not raw_page.isdigit() or api is None:
        return None

    raw_account = ad_account_id or getattr(service, "ad_account_id", None)
    normalized_account_id = None
    if raw_account:
        raw_text = str(raw_account).strip()
        normalized_account_id = (
            raw_text if raw_text.startswith("act_") else f"act_{raw_text}"
        )

    engine = getattr(getattr(api, "_request_budget", None), "engine", None)

    def load():
        from app.delivery.budget import RequestDeferred

        page_token = None
        user_page_obj = page_cls(raw_page, api=api)
        combined = None
        try:
            combined = dict(
                user_page_obj.api_get(
                    fields=[
                        "access_token",
                        "connected_instagram_account{id}",
                        "instagram_business_account{id}",
                    ]
                )
            )
        except RequestDeferred:
            raise
        except Exception as exc:
            if not _is_expected_meta_capability_error(exc):
                _raise_transient_lookup_error(exc)
            try:
                combined = dict(user_page_obj.api_get(fields=["access_token"]))
            except RequestDeferred:
                raise
            except Exception as token_exc:
                if _is_expected_meta_capability_error(token_exc):
                    return {"status": "unavailable", "id": None}
                _raise_transient_lookup_error(token_exc)

        if _has_linked_ig_id(combined):
            return {"status": "has_linked_ig", "id": None}

        raw_token = combined.get("access_token") if isinstance(combined, Mapping) else None
        if isinstance(raw_token, str) and raw_token.strip():
            page_token = raw_token.strip()
        if not page_token:
            return {"status": "unavailable", "id": None}

        page_api = _build_page_api(service, page_token, normalized_account_id)
        page_obj = page_cls(raw_page, api=page_api)

        try:
            linked_check = dict(
                page_obj.api_get(
                    fields=[
                        "connected_instagram_account{id}",
                        "instagram_business_account{id}",
                    ]
                )
            )
            if _has_linked_ig_id(linked_check):
                return {"status": "has_linked_ig", "id": None}
        except RequestDeferred:
            raise
        except Exception as exc:
            if not _is_expected_meta_capability_error(exc):
                _raise_transient_lookup_error(exc)

        def fetch_existing_pbia():
            if not hasattr(page_obj, "get_page_backed_instagram_accounts"):
                return None
            existing = service._collect_cursor(
                page_obj.get_page_backed_instagram_accounts(
                    fields=["id"],
                    params={"limit": 5, "summary": False},
                ),
                max_items=5,
                allow_partial=True,
            )
            for row in existing:
                ig_id = str(row.get("id") or "").strip()
                if ig_id.isdigit():
                    return ig_id
            return None

        try:
            existing_id = fetch_existing_pbia()
            if existing_id:
                return {"status": "pbia", "id": existing_id}
        except RequestDeferred:
            raise
        except Exception as exc:
            if _is_expected_meta_capability_error(exc):
                return {"status": "unavailable", "id": None}
            _raise_transient_lookup_error(exc)

        if hasattr(page_obj, "create_page_backed_instagram_account"):
            try:
                created = dict(page_obj.create_page_backed_instagram_account())
                ig_id = str(created.get("id") or "").strip()
                if ig_id.isdigit():
                    if _is_usable_engine(engine):
                        from app.delivery.cache import invalidate_metadata_pattern

                        try:
                            invalidate_metadata_pattern(
                                f"instagram_accounts:v3:%:{raw_page}",
                                getattr(service, "access_token", None),
                                engine,
                            )
                        except Exception:
                            pass
                    return {"status": "pbia", "id": ig_id}
            except RequestDeferred:
                raise
            except Exception as exc:
                if _is_expected_meta_capability_error(exc):
                    if hasattr(page_api, "_budget_writes"):
                        page_api._budget_writes = 0
                    try:
                        recovered_id = fetch_existing_pbia()
                        if recovered_id:
                            return {"status": "pbia", "id": recovered_id}
                    except RequestDeferred:
                        raise
                    except Exception as rec_exc:
                        if not _is_expected_meta_capability_error(rec_exc):
                            _raise_transient_lookup_error(rec_exc)
                    return {"status": "unavailable", "id": None}
                _raise_transient_lookup_error(exc)

        return {"status": "unavailable", "id": None}

    if _is_usable_engine(engine):
        from app.delivery import config
        from app.delivery.cache import cached_metadata

        cache_key = "page_backed_ig:v2:" + config.GRAPH_VERSION + ":" + raw_page
        outcome = cached_metadata(
            cache_key,
            getattr(service, "access_token", None),
            engine,
            load,
            force_refresh=False,
        )
    else:
        outcome = load()

    if isinstance(outcome, Mapping):
        return outcome.get("id")
    if isinstance(outcome, str) and outcome.isdigit():
        return outcome
    return None


def create_ad_creative_with_instagram_identity(
    service,
    account,
    params,
    object_story_spec,
    *,
    creative_data,
    page_id,
    ad_account_id,
    page_cls,
):
    explicit_ig = (
        creative_data.get("instagramId")
        or creative_data.get("instagram_user_id")
        or creative_data.get("instagram_actor_id")
    )
    include_ig_placements = creative_data.get("include_instagram_placements", True)
    auto_resolved_pbia = None
    instagram_id = explicit_ig

    if not instagram_id and page_id and include_ig_placements:
        auto_resolved_pbia = resolve_page_backed_instagram_id(
            service, page_id, ad_account_id, page_cls=page_cls
        )
        instagram_id = auto_resolved_pbia

    if instagram_id:
        object_story_spec["instagram_user_id"] = instagram_id
    elif include_ig_placements:
        params["use_page_actor_override"] = True

    try:
        return account.create_ad_creative(params=params)
    except FacebookRequestError as exc:
        if auto_resolved_pbia and _is_instagram_identity_rejection(exc):
            parent_api = getattr(service, "api", None)
            if parent_api is not None and hasattr(parent_api, "_budget_writes"):
                writes = getattr(parent_api, "_budget_writes", 0)
                if isinstance(writes, int) and writes > 0:
                    parent_api._budget_writes = writes - 1
            fallback_spec = {
                k: v for k, v in object_story_spec.items() if k != "instagram_user_id"
            }
            fallback_params = {
                **params,
                "object_story_spec": fallback_spec,
                "use_page_actor_override": True,
            }
            result = account.create_ad_creative(params=fallback_params)
            engine = getattr(getattr(parent_api, "_request_budget", None), "engine", None)
            raw_page = str(page_id or "").strip()
            if raw_page.isdigit() and _is_usable_engine(engine):
                from app.delivery import config
                from app.delivery.cache import cached_metadata

                cache_key = "page_backed_ig:v2:" + config.GRAPH_VERSION + ":" + raw_page
                try:
                    cached_metadata(
                        cache_key,
                        getattr(service, "access_token", None),
                        engine,
                        lambda: {"status": "unavailable", "id": None},
                        force_refresh=True,
                    )
                except Exception:
                    pass
            return result
        raise
