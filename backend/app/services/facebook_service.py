from app.telemetry.runtime import capture_exception
import os
import re
from facebook_business.adobjects.adaccount import AdAccount
from facebook_business.adobjects.business import Business
from facebook_business.adobjects.campaign import Campaign
from facebook_business.adobjects.adset import AdSet
from facebook_business.adobjects.adimage import AdImage
from facebook_business.adobjects.adcreative import AdCreative
from facebook_business.adobjects.ad import Ad
from facebook_business.adobjects.advideo import AdVideo
from facebook_business.adobjects.page import Page
from dotenv import load_dotenv
from pathlib import Path
from facebook_business.adobjects.user import User
from facebook_business.exceptions import FacebookRequestError
import time
import threading
import hashlib
from copy import deepcopy
from app.services.campaign_validation import campaign_params, adset_params
from app.delivery.media import download_media
from app.delivery.config import GRAPH_VERSION

_META_SECRET_QUERY_RE = re.compile(
    r"(access_token|appsecret_proof|client_secret)=([^&\s\"'<>]+)",
    re.IGNORECASE,
)


def redact_meta_secrets(text: str) -> str:
    """Redact Meta credentials from any string before returning or logging."""
    return _META_SECRET_QUERY_RE.sub(r"\1=[REDACTED]", str(text))


def validate_meta_account_id(value: str) -> str:
    """Validate and normalize a Meta ad account ID (`act_<digits>`)."""
    if not isinstance(value, str):
        raise ValueError("Invalid ad_account_id: must be numeric or act_<digits>")
    cleaned = value.strip()
    if not re.fullmatch(r"(act_)?[0-9]+", cleaned):
        raise ValueError("Invalid ad_account_id: must be numeric or act_<digits>")
    return cleaned if cleaned.startswith("act_") else f"act_{cleaned}"


def validate_meta_object_id(value: str, label: str = "Meta ID") -> str:
    """Validate a Meta numeric object ID (campaign, adset, ad, page, video)."""
    if not isinstance(value, str):
        raise ValueError(f"Invalid {label}: must contain only digits")
    cleaned = value.strip()
    if not re.fullmatch(r"[0-9]+", cleaned):
        raise ValueError(f"Invalid {label}: must contain only digits")
    return cleaned


def sanitize_meta_error(
    exc: Exception,
    default_message: str = "Unable to reach Meta Ads right now. Please try again.",
) -> str:
    """Return a safe user-facing Meta error without leaking URLs or access tokens."""
    if isinstance(exc, FacebookRequestError):
        body = exc.body() if callable(getattr(exc, "body", None)) else {}
        error_obj = body.get("error", {}) if isinstance(body, dict) else {}
        safe_msg = error_obj.get("error_user_msg") or exc.api_error_message()
        if safe_msg:
            return redact_meta_secrets(safe_msg)
        return default_message
    if isinstance(exc, (ValueError, FacebookConnectionError)):
        return redact_meta_secrets(str(exc))
    raw = str(exc)
    if "No Ad Account ID provided" in raw:
        return "No Ad Account ID provided and no default account set."
    if "NoneType" in raw or ("encode" in raw and "None" in raw):
        return "No connected Meta Ads account. Connect Meta Ads in Facebook Campaigns first."
    return default_message

# Load .env from project root (parent of backend)
env_path = Path(__file__).resolve().parent.parent.parent.parent / '.env'
load_dotenv(dotenv_path=env_path)

class FacebookService:
    _accounts_cache = {}
    _accounts_lock = threading.Lock()
    ACCOUNT_CACHE_SECONDS = 3600
    def __init__(self, access_token=None, ad_account_id=None, app_id=None, app_secret=None):
        # Try standard names first, then VITE_ prefixed names (common in this project)
        self.access_token = access_token or os.getenv("FACEBOOK_ACCESS_TOKEN") or os.getenv("VITE_FACEBOOK_ACCESS_TOKEN")
        self.ad_account_id = ad_account_id or os.getenv("FACEBOOK_AD_ACCOUNT_ID") or os.getenv("VITE_FACEBOOK_AD_ACCOUNT_ID")
        self.app_id = app_id or os.getenv("FACEBOOK_APP_ID") or os.getenv("VITE_FACEBOOK_APP_ID")
        self.app_secret = app_secret or os.getenv("FACEBOOK_APP_SECRET") or os.getenv("VITE_FACEBOOK_APP_SECRET")
        self.api = None
        self.account = None

        if self.access_token and self.ad_account_id:
            self.initialize()

    def initialize(self):
        """Initialize the Facebook API connection."""
        try:
            from app.delivery.budget import create_api
            self.api = create_api(
                app_id=self.app_id,
                app_secret=self.app_secret,
                access_token=self.access_token
            )

            # Only set up the AdAccount object if we have an ID
            if self.ad_account_id:
                account_id = validate_meta_account_id(self.ad_account_id)
                self.account = AdAccount(account_id, api=self.api)

            return True
        except ValueError:
            raise
        except Exception as e:
            capture_exception(e, "facebook_service.initialize")
            raise RuntimeError(sanitize_meta_error(e, "Facebook API initialization failed.")) from None


    def get_ad_accounts(self, force_refresh=False):
        if not self.api:
            self.initialize()
        selected_id = self.ad_account_id
        if selected_id and not selected_id.startswith('act_'):
            selected_id = f'act_{selected_id}'
        from app.delivery.cache import cached_metadata
        from app.delivery import config

        def load():
            me = User(fbid='me', api=self.api)
            fields = ['id', 'name', 'account_id', 'account_status', 'currency', 'timezone_name', 'min_daily_budget', 'business_name', 'balance', 'amount_spent']
            accounts = sorted([dict(acc) for acc in me.get_ad_accounts(fields=fields, params={'limit': 200})], key=lambda acc: acc.get('name', '').casefold())
            return [account for account in accounts if account.get('id') == selected_id] if selected_id else accounts
        return cached_metadata('accounts:' + config.GRAPH_VERSION + ':' + (selected_id or 'all'), self.access_token, self.api._request_budget.engine, load, force_refresh=force_refresh)

    def get_account_details(self, ad_account_id):
        return dict(self._get_account(ad_account_id).api_get(fields=['id', 'name', 'currency', 'timezone_name', 'min_daily_budget']))

    @staticmethod
    def _collect_cursor(cursor, max_items=500, *, allow_partial=False, partial_flag=None):
        from app.delivery.budget import RequestDeferred

        items = []
        try:
            for item in cursor:
                items.append(dict(item))
                if len(items) >= max_items:
                    break
        except RequestDeferred:
            raise
        except Exception:
            if allow_partial and items:
                if partial_flag is not None:
                    partial_flag["partial"] = True
                return items
            raise
        return items

    @staticmethod
    def _extract_conversions(actions) -> float:
        """Sum conversions without double-counting overlapping Meta pixel and standard action types."""
        by_type: dict[str, float] = {}
        for action in actions or []:
            if not isinstance(action, dict):
                continue
            action_type = action.get("action_type")
            if not action_type:
                continue
            try:
                by_type[action_type] = by_type.get(action_type, 0.0) + float(action.get("value", 0) or 0)
            except (TypeError, ValueError):
                continue
        # Meta often reports both `purchase` and `offsite_conversion.fb_pixel_purchase`
        # for the same event (and likewise for leads); prefer the pixel-specific type
        # when present instead of summing both.
        purchases = by_type.get(
            "offsite_conversion.fb_pixel_purchase",
            by_type.get("purchase", 0.0),
        )
        leads = by_type.get(
            "offsite_conversion.fb_pixel_lead",
            by_type.get("lead", 0.0),
        )
        return purchases + leads

    def get_custom_audiences(self, ad_account_id, force_refresh=False):
        if not self.api:
            self.initialize()
        normalized_account_id = validate_meta_account_id(ad_account_id)

        def load():
            from app.delivery.budget import RequestDeferred

            account = self._get_account(normalized_account_id)
            merged = {}
            any_succeeded = False
            primary_error = None
            partial_state = {"partial": False}

            def add_audiences(raw_items):
                for raw in raw_items:
                    item = dict(raw) if not isinstance(raw, dict) else raw
                    audience_id = str(item.get('id') or '').strip()
                    if not audience_id:
                        continue
                    name = str(item.get('name') or '').strip()
                    subtype = str(item.get('subtype') or '').strip()
                    existing = merged.get(audience_id)
                    if existing is None:
                        merged[audience_id] = {
                            'id': audience_id,
                            'name': name or audience_id,
                            'subtype': subtype,
                        }
                    else:
                        if existing['name'] == audience_id and name:
                            existing['name'] = name
                        if not existing['subtype'] and subtype:
                            existing['subtype'] = subtype

            def fetch_with_params(extra_params=None):
                params = {'limit': 100, 'summary': False}
                if extra_params:
                    params.update(extra_params)
                try:
                    return self._collect_cursor(
                        account.get_custom_audiences(
                            fields=['id', 'name', 'subtype'],
                            params=params,
                        ),
                        allow_partial=True,
                        partial_flag=partial_state,
                    )
                except RequestDeferred:
                    raise
                except Exception:
                    return self._collect_cursor(
                        account.get_custom_audiences(
                            fields=['id', 'name'],
                            params=params,
                        ),
                        allow_partial=True,
                        partial_flag=partial_state,
                    )

            try:
                add_audiences(fetch_with_params())
                any_succeeded = True
            except RequestDeferred:
                raise
            except Exception as exc:
                primary_error = exc

            business_id = None
            try:
                account_meta = dict(account.api_get(fields=['business']))
                business = account_meta.get('business')
                if isinstance(business, dict):
                    business_id = business.get('id')
            except RequestDeferred:
                raise
            except Exception:
                business_id = None

            if business_id:
                try:
                    add_audiences(fetch_with_params({'business_id': str(business_id)}))
                    any_succeeded = True
                except RequestDeferred:
                    raise
                except Exception as exc:
                    if primary_error is None:
                        primary_error = exc

            if not merged:
                try:
                    add_audiences(fetch_with_params({'fetch_primary_audience': True}))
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
                key=lambda audience: audience.get('name', '').casefold(),
            )
            if partial_state["partial"] or primary_error is not None:
                from app.delivery.cache import PartialResult

                return PartialResult(result)
            return result

        engine = getattr(getattr(self.api, '_request_budget', None), 'engine', None)
        if engine is not None:
            from app.delivery.cache import cached_metadata
            from app.delivery import config

            cache_key = (
                'custom_audiences:v2:'
                + config.GRAPH_VERSION
                + ':'
                + normalized_account_id
            )
            return cached_metadata(
                cache_key,
                self.access_token,
                engine,
                load,
                force_refresh=force_refresh,
            )
        direct = load()
        from app.delivery.cache import PartialResult
        return direct.payload if isinstance(direct, PartialResult) else direct

    def _fetch_page_instagram_candidates(self, target_page_id):
        from app.delivery.budget import RequestDeferred

        page_obj = Page(target_page_id, api=self.api)
        candidates = []
        any_succeeded = False
        first_error = None

        for field_name in (
            'connected_instagram_account',
            'instagram_business_account',
        ):
            data = None
            last_exc = None
            for field_spec in (
                f'{field_name}{{id,username,name}}',
                f'{field_name}{{id,username}}',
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

        try:
            page_igs = self._collect_cursor(
                page_obj.get_instagram_accounts(
                    fields=['id', 'username'],
                    params={'limit': 200, 'summary': False},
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

        return candidates, any_succeeded, first_error

    def get_instagram_accounts(self, ad_account_id, page_id=None, force_refresh=False):
        if not self.api:
            self.initialize()
        normalized_account_id = validate_meta_account_id(ad_account_id)
        normalized_page_id = (
            validate_meta_object_id(page_id, "Facebook page ID") if page_id else None
        )

        def load():
            from app.delivery.budget import RequestDeferred, create_api

            account = self._get_account(normalized_account_id)
            merged = {}
            any_succeeded = False
            primary_error = None
            partial_state = {"partial": False}

            def add_accounts(raw_items, *, from_page=False):
                added = False
                for raw in raw_items:
                    if not raw:
                        continue
                    item = dict(raw) if not isinstance(raw, dict) else raw
                    ig_id = str(item.get('id') or '').strip()
                    if not ig_id:
                        continue
                    added = True
                    username = str(item.get('username') or '').strip().lstrip('@')
                    name = str(item.get('name') or '').strip()
                    existing = merged.get(ig_id)
                    if existing is None:
                        merged[ig_id] = {
                            'id': ig_id,
                            'username': username,
                            'name': name or username or ig_id,
                            'is_page_account': from_page,
                        }
                    else:
                        if from_page:
                            existing['is_page_account'] = True
                        if not existing['username'] and username:
                            existing['username'] = username
                        if (
                            not existing['name'] or existing['name'] == ig_id
                        ) and (name or username):
                            existing['name'] = name or username
                return added

            if normalized_page_id:
                page_candidates, page_ok, page_err = self._fetch_page_instagram_candidates(
                    normalized_page_id
                )
                if page_ok:
                    any_succeeded = True
                if page_err is not None and primary_error is None:
                    primary_error = page_err
                found_page_ig = add_accounts(page_candidates, from_page=True)
                if not found_page_ig:
                    page_token = None
                    try:
                        token_data = dict(
                            Page(normalized_page_id, api=self.api).api_get(
                                fields=['access_token']
                            )
                        )
                        raw_token = token_data.get('access_token')
                        if isinstance(raw_token, str) and raw_token.strip():
                            page_token = raw_token.strip()
                    except RequestDeferred:
                        raise
                    except Exception:
                        page_token = None
                    if page_token:
                        budget = getattr(self.api, '_request_budget', None)
                        page_api = create_api(
                            access_token=page_token,
                            app_id=self.app_id,
                            app_secret=self.app_secret,
                            budget=budget,
                        )
                        page_api._budget_account_id = normalized_account_id
                        page_service = FacebookService.__new__(FacebookService)
                        page_service.api = page_api
                        (
                            token_candidates,
                            token_ok,
                            token_err,
                        ) = page_service._fetch_page_instagram_candidates(
                            normalized_page_id
                        )
                        if token_ok:
                            any_succeeded = True
                        if token_err is not None and primary_error is None:
                            primary_error = token_err
                        add_accounts(token_candidates, from_page=True)

            partial_state = {"partial": False}
            for loader in (
                lambda: account.get_instagram_accounts(
                    fields=['id', 'username'],
                    params={'limit': 200, 'summary': False},
                ),
                lambda: account.get_connected_instagram_accounts(
                    fields=['id', 'username'],
                    params={'limit': 200, 'summary': False},
                ),
            ):
                try:
                    add_accounts(
                        self._collect_cursor(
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
                    not item.get('is_page_account', False),
                    (
                        item.get('username')
                        or item.get('name')
                        or item.get('id')
                        or ''
                    ).casefold(),
                ),
            )
            if partial_state["partial"] or primary_error is not None:
                from app.delivery.cache import PartialResult

                return PartialResult(result)
            return result

        engine = getattr(getattr(self.api, '_request_budget', None), 'engine', None)
        if engine is not None:
            from app.delivery.cache import cached_metadata
            from app.delivery import config

            cache_key = (
                'instagram_accounts:v2:'
                + config.GRAPH_VERSION
                + ':'
                + normalized_account_id
                + ':'
                + (normalized_page_id or 'all')
            )
            return cached_metadata(
                cache_key,
                self.access_token,
                engine,
                load,
                force_refresh=force_refresh,
            )
        direct = load()
        from app.delivery.cache import PartialResult
        return direct.payload if isinstance(direct, PartialResult) else direct

    def _get_account(self, ad_account_id=None):
        """Helper to get AdAccount object."""
        if not self.api:
            self.initialize()
        if ad_account_id:
            normalized = validate_meta_account_id(ad_account_id)
            self.api._budget_account_id = normalized
            return AdAccount(normalized, api=self.api)

        if self.account:
            return self.account

        raise Exception("No Ad Account ID provided and no default account set.")

    def get_insights(self, ad_account_id=None, level='campaign', date_preset='last_30d',
                     time_range=None, breakdown=None):
        """Fetch performance insights for an ad account.

        Args:
            ad_account_id: act_xxx account id (optional; defaults to env)
            level: 'account' | 'campaign' | 'adset' | 'ad'
            date_preset: today, yesterday, last_7d, last_14d, last_30d, last_90d, maximum
            time_range: {'since':'YYYY-MM-DD','until':'YYYY-MM-DD'} — overrides date_preset
            breakdown: optional FB breakdown (e.g. 'age', 'gender', 'country')
        """
        account = self._get_account(ad_account_id)

        fields = [
            'account_id', 'account_name',
            'campaign_id', 'campaign_name',
            'adset_id', 'adset_name',
            'ad_id', 'ad_name',
            'spend', 'impressions', 'reach', 'frequency',
            'clicks', 'unique_clicks', 'ctr', 'unique_ctr',
            'cpc', 'cpm', 'cpp',
            'actions', 'action_values',
            'purchase_roas', 'website_purchase_roas',
            'cost_per_action_type', 'cost_per_unique_click',
            'video_p25_watched_actions', 'video_p50_watched_actions',
            'video_p75_watched_actions', 'video_p100_watched_actions',
            'date_start', 'date_stop',
        ]

        params = {'level': level}
        if time_range:
            params['time_range'] = time_range
        else:
            params['date_preset'] = date_preset
        if breakdown:
            params['breakdowns'] = breakdown

        try:
            insights = account.get_insights(fields=fields, params=params)
            results = []
            for row in insights:
                d = dict(row)
                # Convert nested list-of-dict Facebook structures to plain JSON-safe
                for key in ('actions', 'action_values', 'cost_per_action_type',
                            'purchase_roas', 'website_purchase_roas',
                            'video_p25_watched_actions', 'video_p50_watched_actions',
                            'video_p75_watched_actions', 'video_p100_watched_actions'):
                    if key in d and d[key] is not None:
                        d[key] = [dict(x) for x in d[key]]
                results.append(d)
            return results
        except Exception as e:
            capture_exception(e, "facebook_service.get_insights")
            print(f"Error fetching insights: {e}")
            raise

    def get_campaigns(self, ad_account_id=None):
        """Fetch all campaigns from the ad account."""
        account = self._get_account(ad_account_id)

        fields = [
            Campaign.Field.id,
            Campaign.Field.name,
            Campaign.Field.objective,
            Campaign.Field.status,
            Campaign.Field.daily_budget,
            Campaign.Field.lifetime_budget,
            Campaign.Field.budget_remaining,
            Campaign.Field.bid_strategy,
            'special_ad_categories',
            'special_ad_category_country',
            'is_adset_budget_sharing_enabled',
        ]


        return account.get_campaigns(fields=fields)

    def create_campaign(self, campaign_data, ad_account_id=None):
        currency = campaign_data.get('currency')
        if not currency and (campaign_data.get('budgetType') or campaign_data.get('budget_type')) == 'CBO':
            currency = self.get_account_details(ad_account_id).get('currency')
        return self._get_account(ad_account_id).create_campaign(
            params=campaign_params(campaign_data, currency=currency)
        )

    def get_pixels(self, ad_account_id=None):
        """Fetch all pixels for the ad account."""
        from facebook_business.adobjects.adspixel import AdsPixel

        account = self._get_account(ad_account_id)

        fields = [
            AdsPixel.Field.id,
            AdsPixel.Field.name,
        ]

        pixels = account.get_ads_pixels(fields=fields)
        return [dict(pixel) for pixel in pixels]

    def get_pages(self, ad_account_id=None, force_refresh=False):
        if not self.api:
            self.initialize()
        normalized_account_id = None
        if ad_account_id:
            normalized_account_id = (
                ad_account_id
                if ad_account_id.startswith('act_')
                else f'act_{ad_account_id}'
            )

        def _collect(cursor, max_items=500):
            items = []
            for page in cursor:
                items.append(dict(page))
                if len(items) >= max_items:
                    break
            return items

        def load():
            from app.delivery.budget import RequestDeferred

            fields = ['id', 'name', 'category']
            params = {'limit': 200}
            merged = {}
            any_succeeded = False
            primary_error = None

            def add_pages(raw_pages):
                for page in raw_pages:
                    page_id = str(page.get('id') or '').strip()
                    if not page_id or page_id in merged:
                        continue
                    merged[page_id] = {
                        'id': page_id,
                        'name': page.get('name') or page_id,
                        'category': page.get('category') or '',
                    }

            if normalized_account_id:
                had_error = False
                account = self._get_account(normalized_account_id)
                try:
                    add_pages(_collect(account.get_promote_pages(fields=fields, params=params)))
                    any_succeeded = True
                except RequestDeferred:
                    raise
                except Exception as exc:
                    primary_error = exc
                    had_error = True

                business_id = None
                try:
                    account_meta = dict(account.api_get(fields=['business']))
                    business = account_meta.get('business')
                    if isinstance(business, dict):
                        business_id = business.get('id')
                except RequestDeferred:
                    raise
                except Exception:
                    business_id = None

                if business_id:
                    biz = Business(str(business_id), api=self.api)
                    for loader in (
                        lambda: biz.get_owned_pages(fields=fields, params=params),
                        lambda: biz.get_client_pages(fields=fields, params=params),
                    ):
                        try:
                            add_pages(_collect(loader()))
                            any_succeeded = True
                        except RequestDeferred:
                            raise
                        except Exception:
                            had_error = True

                try:
                    add_pages(
                        _collect(
                            User(fbid='me', api=self.api).get_accounts(
                                fields=fields, params=params
                            )
                        )
                    )
                    any_succeeded = True
                except RequestDeferred:
                    raise
                except Exception as exc:
                    had_error = True
                    if not any_succeeded:
                        raise primary_error or exc
            else:
                had_error = False
                add_pages(
                    _collect(
                        User(fbid='me', api=self.api).get_accounts(
                            fields=fields, params=params
                        )
                    )
                )

            result = sorted(
                merged.values(), key=lambda page: page.get('name', '').casefold()
            )
            if had_error:
                from app.delivery.cache import PartialResult

                return PartialResult(result)
            return result

        engine = getattr(getattr(self.api, '_request_budget', None), 'engine', None)
        if engine is not None:
            from app.delivery.cache import cached_metadata
            from app.delivery import config

            cache_key = (
                'pages:v2:' + config.GRAPH_VERSION + ':' + (normalized_account_id or 'me')
            )
            return cached_metadata(
                cache_key,
                self.access_token,
                engine,
                load,
                force_refresh=force_refresh,
            )
        direct = load()
        from app.delivery.cache import PartialResult
        return direct.payload if isinstance(direct, PartialResult) else direct

    def get_adsets(self, ad_account_id=None, campaign_id=None):
        """Fetch all ad sets."""
        fields = [
            AdSet.Field.id,
            AdSet.Field.name,
            AdSet.Field.status,
            AdSet.Field.daily_budget,
            AdSet.Field.targeting,
            AdSet.Field.optimization_goal,
            AdSet.Field.billing_event,
            AdSet.Field.bid_amount,
            AdSet.Field.promoted_object,
            AdSet.Field.campaign_id,
        ]

        if campaign_id:
            # Fetch from campaign
            safe_campaign_id = validate_meta_object_id(campaign_id, "campaign_id")
            if not self.api:
                self.initialize()
            campaign = Campaign(safe_campaign_id, api=self.api)
            return campaign.get_ad_sets(fields=fields)

        account = self._get_account(ad_account_id)
        return account.get_ad_sets(fields=fields)

    def get_ads(self, adset_id):
        """Fetch all ads for a specific ad set."""
        safe_adset_id = validate_meta_object_id(adset_id, "adset_id")
        if not self.api:
            self.initialize()
        adset = AdSet(safe_adset_id, api=self.api)
        fields = [
            Ad.Field.id,
            Ad.Field.name,
            Ad.Field.status,
            Ad.Field.creative,
        ]
        return adset.get_ads(fields=fields)

    def create_adset(self, adset_data, ad_account_id=None):
        account = self._get_account(ad_account_id)
        data = dict(adset_data)
        campaign_id = data.get('campaign_id')
        if campaign_id:
            safe_campaign_id = validate_meta_object_id(str(campaign_id), "campaign_id")
            data['campaign_id'] = safe_campaign_id
            campaign = Campaign(safe_campaign_id, api=self.api).api_get(fields=['objective', 'daily_budget', 'lifetime_budget', 'bid_strategy'])
            data['objective'] = campaign['objective']
            data['budgetType'] = 'CBO' if campaign.get('daily_budget') or campaign.get('lifetime_budget') else 'ABO'
            if data['budgetType'] == 'CBO':
                data['bidStrategy'] = campaign.get('bid_strategy') or 'LOWEST_COST_WITHOUT_CAP'
        details = self.get_account_details(ad_account_id)
        params = adset_params(
            data,
            details.get('timezone_name'),
            currency=details.get('currency'),
        )
        if 'daily_budget' in params and details.get('min_daily_budget') is None:
            raise ValueError('Ad account minimum daily budget is unavailable. Sync the ad account.')
        minimum = int(details.get('min_daily_budget') or 1)
        if 'daily_budget' in params and params['daily_budget'] < minimum:
            raise ValueError('Daily budget is below the ad account minimum.')
        return account.create_ad_set(params=params)

    def upload_image(self, image_path_or_url, ad_account_id=None):
        """Upload an image from a public URL to the ad library."""
        account = self._get_account(ad_account_id)
        with download_media(image_path_or_url) as local_path:
            image = AdImage(parent_id=account.get_id_assured(), api=self.api)
            image[AdImage.Field.filename] = local_path
            image.remote_create()
            return image[AdImage.Field.hash]

    def upload_video(self, video_path_or_url, ad_account_id=None, wait_for_ready=True, timeout=600):
        """Upload a public video URL and optionally wait for processing."""
        account = self._get_account(ad_account_id)
        with download_media(video_path_or_url, video=True) as local_path:
            video = AdVideo(parent_id=account.get_id_assured(), api=self.api)
            video[AdVideo.Field.filepath] = local_path
            video.remote_create()
            video_id = video['id']

        if wait_for_ready:
            status = self.wait_for_video_ready(video_id, timeout=timeout)
        else:
            status = self.get_video_status(video_id)

        thumbnails = []
        if status.get('status') == 'ready':
            try:
                thumbnails = self.get_video_thumbnails(video_id)
            except Exception as e:
                capture_exception(e, "facebook_service.upload_video")

        return {
            'video_id': video_id,
            'status': status.get('status', 'processing'),
            'thumbnails': thumbnails,
        }

    def get_video_status(self, video_id):
        """Check the processing status of a video.

        Returns:
            dict with status ('processing', 'ready', 'error')
        """
        import requests

        if not isinstance(video_id, str) or not re.fullmatch(r"[0-9]+", video_id):
            raise ValueError("Facebook video ID must contain only digits")
        url = f"https://graph.facebook.com/{GRAPH_VERSION}/{video_id}"
        params = {
            'fields': 'id,status,length,source'
        }

        def send():
            return requests.get(
                url,
                params=params,
                headers={"Authorization": "Bearer " + self.access_token},
                timeout=30,
                allow_redirects=False,
            )
        from app.delivery.budget import RequestBudget
        budget = getattr(self.api, "_request_budget", None)
        response = budget.call(
            send, account_id=self.ad_account_id, lane="interactive"
        ) if isinstance(budget, RequestBudget) else send()
        if 300 <= response.status_code < 400:
            raise ValueError("Facebook returned an unexpected redirect")
        data = response.json()

        if 'error' in data:
            return {'status': 'error', 'error': data['error'].get('message', 'Unknown error')}

        # Facebook video status can be: processing, ready, error
        fb_status = data.get('status', {})
        if isinstance(fb_status, dict):
            video_status = fb_status.get('video_status', 'processing').lower()
        else:
            video_status = str(fb_status).lower()

        return {
            'status': video_status,
            'video_id': video_id,
            'length': data.get('length'),
            'source': data.get('source')
        }

    def wait_for_video_ready(self, video_id, timeout=600, interval=10):
        """Wait for video processing to complete.

        Args:
            video_id: Facebook video ID
            timeout: Max seconds to wait
            interval: Seconds between status checks

        Returns:
            dict with final status
        """
        start_time = time.time()

        while (time.time() - start_time) < timeout:
            status = self.get_video_status(video_id)
            print(f"Video {video_id} status: {status.get('status')}")

            if status.get('status') == 'ready':
                return status
            elif status.get('status') == 'error':
                raise Exception(f"Video processing failed: {status.get('error', 'Unknown error')}")

            time.sleep(interval)

        raise Exception(f"Video processing timeout after {timeout} seconds")

    def get_video_thumbnails(self, video_id):
        """Get auto-generated thumbnails for a video.

        Returns:
            list of thumbnail URLs
        """
        import requests

        if not isinstance(video_id, str) or not re.fullmatch(r"[0-9]+", video_id):
            raise ValueError("Facebook video ID must contain only digits")
        url = f"https://graph.facebook.com/{GRAPH_VERSION}/{video_id}/thumbnails"
        params = {}

        def send():
            return requests.get(
                url,
                params=params,
                headers={"Authorization": "Bearer " + self.access_token},
                timeout=30,
                allow_redirects=False,
            )
        from app.delivery.budget import RequestBudget
        budget = getattr(self.api, "_request_budget", None)
        response = budget.call(
            send, account_id=self.ad_account_id, lane="interactive"
        ) if isinstance(budget, RequestBudget) else send()
        if 300 <= response.status_code < 400:
            raise ValueError("Facebook returned an unexpected redirect")
        data = response.json()

        if 'error' in data:
            print(f"Thumbnail fetch error: {data['error']}")
            return []

        thumbnails = []
        for thumb in data.get('data', []):
            if 'uri' in thumb:
                thumbnails.append(thumb['uri'])

        return thumbnails

    def create_creative(self, creative_data, ad_account_id=None):
        """Create an ad creative (supports both image and video)."""
        account = self._get_account(ad_account_id)

        page_id = creative_data.get('page_id')
        image_hash = creative_data.get('image_hash')
        video_id = creative_data.get('video_id')

        # Determine if this is a video or image creative
        if video_id:
            # Video creative
            object_story_spec = {
                'page_id': page_id,
                'video_data': {
                    'video_id': video_id,
                    'message': creative_data.get('primary_text', ''),
                    'title': creative_data.get('headline', ''),
                    'call_to_action': {
                        'type': creative_data.get('cta', 'LEARN_MORE'),
                        'value': {
                            'link': creative_data.get('website_url')
                        }
                    }
                }
            }

            # Add description and custom thumbnail if provided
            if creative_data.get('description'):
                object_story_spec['video_data']['link_description'] = creative_data['description']
            if creative_data.get('thumbnail_url'):
                object_story_spec['video_data']['image_url'] = creative_data['thumbnail_url']
        else:
            # Image creative (existing logic)
            object_story_spec = {
                'page_id': page_id,
                'link_data': {
                    'image_hash': image_hash,
                    'link': creative_data.get('website_url'),
                    'message': creative_data.get('primary_text'),
                    'name': creative_data.get('headline'),
                    'description': creative_data.get('description'),
                    'call_to_action': {
                        'type': creative_data.get('cta', 'LEARN_MORE'),
                        'value': {
                            'link': creative_data.get('website_url')
                        }
                    }
                }
            }

        instagram_id = creative_data.get('instagramId') or creative_data.get('instagram_user_id') or creative_data.get('instagram_actor_id')
        if instagram_id:
            object_story_spec['instagram_user_id'] = instagram_id

        params = {
            AdCreative.Field.name: creative_data.get('creativeName') or creative_data.get('name'),
            'url_tags': creative_data.get('urlParameters') or creative_data.get('url_tags') or '',
            AdCreative.Field.object_story_spec: object_story_spec,
        }
        if not instagram_id:
            # Mirrors Ads Manager's "Use Facebook Page": Instagram placements run
            # under the Page identity without requiring a linked Instagram account.
            params['use_page_actor_override'] = True

        return account.create_ad_creative(params=params)

    def create_ad(self, ad_data, ad_account_id=None):
        """Create an ad."""
        account = self._get_account(ad_account_id)

        params = {
            Ad.Field.name: ad_data.get('name'),
            Ad.Field.adset_id: ad_data.get('adset_id'),
            Ad.Field.creative: {'creative_id': ad_data.get('creative_id')},
            Ad.Field.status: ad_data.get('status') or 'PAUSED',
        }

        return account.create_ad(params=params)

    def get_campaign_insights(self, campaign_id, date_preset='last_30d', since=None, until=None):
        """Fetch spend/impressions/clicks/conversions for a single campaign via
        the Graph API `insights` edge. The plain campaign list only returns
        metadata (name, status, budget) — this is what the cross-platform
        Overview page needs for the Meta side."""
        safe_campaign_id = validate_meta_object_id(str(campaign_id), "campaign_id")
        if not self.api:
            self.initialize()
        campaign = Campaign(safe_campaign_id, api=self.api)

        fields = [
            'spend',
            'impressions',
            'clicks',
            'ctr',
            'cpc',
            'actions',
        ]
        params = {}
        if since and until:
            params['time_range'] = {'since': since, 'until': until}
        else:
            params['date_preset'] = date_preset

        insights = campaign.get_insights(fields=fields, params=params)
        if not insights:
            return {
                'campaign_id': campaign_id,
                'spend': 0.0,
                'impressions': 0,
                'clicks': 0,
                'ctr': 0.0,
                'cpc': 0.0,
                'conversions': 0,
            }

        row = insights[0]
        conversions = int(self._extract_conversions(row.get('actions', [])))

        return {
            'campaign_id': campaign_id,
            'spend': float(row.get('spend', 0) or 0),
            'impressions': int(row.get('impressions', 0) or 0),
            'clicks': int(row.get('clicks', 0) or 0),
            'ctr': float(row.get('ctr', 0) or 0),
            'cpc': float(row.get('cpc', 0) or 0),
            'conversions': conversions,
        }

    def get_campaign_insights_summary(self, ad_account_id=None, date_preset='last_30d'):
        """Fetch campaign-level spend/impressions/clicks/conversions for the whole
        ad account in a single paged insights query instead of one call per campaign."""
        account = self._get_account(ad_account_id)
        fields = [
            'campaign_id',
            'campaign_name',
            'spend',
            'impressions',
            'clicks',
            'actions',
        ]
        params = {
            'level': 'campaign',
            'date_preset': date_preset,
            'limit': 200,
        }
        rows = self._collect_cursor(
            account.get_insights(fields=fields, params=params),
            max_items=500,
            allow_partial=True,
        )
        results = []
        for row in rows:
            conversions = self._extract_conversions(row.get('actions', []))
            results.append(
                {
                    'campaign_id': str(row.get('campaign_id') or ''),
                    'campaign_name': row.get('campaign_name') or str(row.get('campaign_id') or ''),
                    'spend': float(row.get('spend', 0) or 0),
                    'impressions': int(row.get('impressions', 0) or 0),
                    'clicks': int(row.get('clicks', 0) or 0),
                    'conversions': conversions,
                }
            )
        return results

    def search_locations(self, query, location_type='city', limit=10, ad_account_id=None):
        """Search Meta's location catalog (GET /search?type=adgeolocation).

        The ad account's /targetingsearch edge only covers interests, behaviors
        and demographics, so it never returns countries, regions or cities.
        """
        # Initializes the API and scopes the request budget to the ad account.
        self._get_account(ad_account_id)

        params = {
            'q': query,
            'type': 'adgeolocation',
            'location_types': location_type.split(','),
            'limit': limit,
        }

        return self.api.call('GET', ('search',), params).json().get('data', [])



class FacebookConnectionError(Exception):
    """The effective Meta connection is unavailable for provider operations."""

    def __init__(self, message, status_code=404):
        super().__init__(message)
        self.status_code = status_code


def resolve_facebook_service(db, user_id: str) -> FacebookService:
    """Use the same credential and expiry decision exposed by connection status."""
    from app.core.config import settings
    from app.services.meta_connection import resolve_meta_connection

    connection, access_token = resolve_meta_connection(db, user_id)
    if not connection["connected"]:
        if connection["error"]:
            raise FacebookConnectionError(
                connection["error"]["message"],
                status_code=409 if connection["state"] == "expired" else 503,
            )
        raise FacebookConnectionError(
            "No connected Meta Ads account. Connect and select one or configure a Facebook system token."
        )
    service = FacebookService(
        access_token=access_token,
        ad_account_id=connection["ad_account_id"],
        app_id=settings.FACEBOOK_APP_ID,
        app_secret=settings.FACEBOOK_APP_SECRET,
    )
    if not service.api:
        service.initialize()
    return service
