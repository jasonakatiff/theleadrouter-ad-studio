"""Meta Page and Ad Account Instagram discovery and Page-Backed IG resolution."""

from __future__ import annotations


def _is_usable_engine(engine):
    return engine is not None and not hasattr(engine, "assert_called")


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
                linked = combined.get(field_name)
                if isinstance(linked, dict):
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
            if last_exc is not None and first_error is None:
                first_error = last_exc
            linked = data.get(field_name) if isinstance(data, dict) else None
            if isinstance(linked, dict):
                candidates.append(linked)

        if not use_page_token_edges and not page_token:
            try:
                token_data = dict(page_obj.api_get(fields=["access_token"]))
                raw_token = token_data.get("access_token")
                if isinstance(raw_token, str) and raw_token.strip():
                    page_token = raw_token.strip()
            except RequestDeferred:
                raise
            except Exception:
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
            if first_error is None:
                first_error = exc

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
                if first_error is None:
                    first_error = exc

    return candidates, page_backed, page_name, page_token, any_succeeded, first_error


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

    def load():
        from app.delivery.budget import RequestDeferred, create_api

        account = service._get_account(normalized_account_id)
        merged = {}
        any_succeeded = False
        primary_error = None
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
                item = dict(raw) if not isinstance(raw, dict) else raw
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
                    if not page_backed and existing.get("is_page_backed"):
                        existing.pop("is_page_backed", None)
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
            found_real_page_ig = add_accounts(page_candidates, from_page=True)
            if not found_real_page_ig and page_token:
                budget = getattr(service.api, "_request_budget", None)
                page_api = create_api(
                    access_token=page_token,
                    app_id=service.app_id,
                    app_secret=service.app_secret,
                    budget=budget,
                )
                page_api._budget_account_id = normalized_account_id
                (
                    token_candidates,
                    token_pbia,
                    token_page_name,
                    _ignored_token,
                    token_ok,
                    token_err,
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
        if partial_state["partial"]:
            from app.delivery.cache import PartialResult

            return PartialResult(result)
        return result

    engine = getattr(getattr(service.api, "_request_budget", None), "engine", None)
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

    def load():
        from app.delivery.budget import RequestDeferred, create_api
        from app.delivery.cache import PartialResult

        page_token = None
        try:
            token_data = dict(
                page_cls(raw_page, api=api).api_get(fields=["access_token"])
            )
            raw_token = token_data.get("access_token")
            if isinstance(raw_token, str) and raw_token.strip():
                page_token = raw_token.strip()
        except RequestDeferred:
            raise
        except Exception:
            return PartialResult(None)

        if not page_token:
            return PartialResult(None)

        budget = getattr(api, "_request_budget", None)
        page_api = create_api(
            access_token=page_token,
            app_id=getattr(service, "app_id", None),
            app_secret=getattr(service, "app_secret", None),
            budget=budget,
        )
        page_api._budget_account_id = normalized_account_id
        page_obj = page_cls(raw_page, api=page_api)

        if hasattr(page_obj, "get_page_backed_instagram_accounts"):
            try:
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
            except RequestDeferred:
                raise
            except Exception:
                return PartialResult(None)

        if hasattr(page_obj, "create_page_backed_instagram_account"):
            try:
                created = dict(page_obj.create_page_backed_instagram_account())
                ig_id = str(created.get("id") or "").strip()
                if ig_id.isdigit():
                    return ig_id
            except RequestDeferred:
                raise
            except Exception:
                return PartialResult(None)

        return PartialResult(None)

    engine = getattr(getattr(api, "_request_budget", None), "engine", None)
    if _is_usable_engine(engine):
        from app.delivery import config
        from app.delivery.cache import cached_metadata

        cache_key = "page_backed_ig:v1:" + config.GRAPH_VERSION + ":" + raw_page
        return cached_metadata(
            cache_key,
            getattr(service, "access_token", None),
            engine,
            load,
            force_refresh=False,
        )
    direct = load()
    from app.delivery.cache import PartialResult

    return direct.payload if isinstance(direct, PartialResult) else direct
