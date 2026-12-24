#!/usr/bin/env python3
"""Seed an isolated localhost `test_delivery_*` PostgreSQL database with rich,
realistic synthetic workspace data for Ad Studio walkthrough video recordings.

Safety guard: refuses to execute unless DATABASE_URL targets localhost/127.0.0.1
and a database name beginning with `test_delivery_`.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def assert_safe_demo_database_url(db_url: str) -> None:
    if not db_url:
        raise RuntimeError("DATABASE_URL is required and must target localhost/test_delivery_*")
    parsed = urlparse(db_url)
    host = (parsed.hostname or "").lower()
    dbname = (parsed.path or "").lstrip("/")
    if host not in {"localhost", "127.0.0.1"} or not dbname.startswith("test_delivery_"):
        raise RuntimeError(
            f"Refusing to seed non-isolated database (host={host!r}, db={dbname!r}). "
            "Use a localhost database named test_delivery_*."
        )


def _write_png_rgb(path: Path, width: int, height: int, rows_bytes: list[bytes]) -> None:
    import struct
    import zlib

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + row for row in rows_bytes)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, level=3))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png)


def render_demo_pngs(uploads_dir: Path) -> None:
    demo_dir = uploads_dir / "demo"
    demo_dir.mkdir(parents=True, exist_ok=True)

    palettes = [
        ((15, 23, 42), (16, 185, 129), (52, 211, 153), (30, 41, 59)),
        ((23, 37, 84), (59, 130, 246), (147, 197, 253), (30, 58, 138)),
        ((24, 24, 27), (245, 158, 11), (253, 224, 71), (39, 39, 42)),
        ((30, 27, 75), (139, 92, 246), (196, 181, 253), (49, 46, 129)),
    ]

    w, h = 360, 360
    for idx in range(1, 29):
        out_path = demo_dir / f"creative_{idx:02d}.png"
        if out_path.exists():
            continue
        bg, accent, hi, card = palettes[(idx - 1) % len(palettes)]
        bar_heights = [45 + ((idx * 29 + b * 41) % 85) for b in range(5)]
        rows: list[bytes] = []
        for y in range(h):
            row = bytearray(w * 3)
            for x in range(w):
                c = bg
                if 14 <= x < w - 14 and 14 <= y < h - 14:
                    if x < 17 or x >= w - 17 or y < 17 or y >= h - 17:
                        c = accent
                    elif 30 <= x < 185 and 28 <= y < 54:
                        c = accent
                    elif 30 <= x < w - 30 and 72 <= y < 226:
                        c = card
                        for b_i, bh in enumerate(bar_heights):
                            bx = 50 + b_i * 54
                            if bx <= x < bx + 36 and (210 - bh) <= y < 210:
                                c = hi if b_i == 3 else accent
                                break
                    elif 30 <= x < 295 and 246 <= y < 260:
                        c = (241, 245, 249)
                    elif 30 <= x < 235 and 270 <= y < 281:
                        c = (148, 163, 184)
                    elif 30 <= x < 190 and 300 <= y < 330:
                        c = hi
                off = x * 3
                row[off] = c[0]
                row[off + 1] = c[1]
                row[off + 2] = c[2]
            rows.append(bytes(row))
        _write_png_rgb(out_path, w, h, rows)

    import subprocess

    for idx in range(1, 25):
        png_file = demo_dir / f"creative_{idx:02d}.png"
        mp4_file = demo_dir / f"creative_{idx:02d}.mp4"
        if mp4_file.exists():
            continue
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loop",
                "1",
                "-i",
                str(png_file),
                "-t",
                "2",
                "-r",
                "15",
                "-pix_fmt",
                "yuv420p",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                str(mp4_file),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def seed() -> dict:
    assert_safe_demo_database_url(os.environ.get("DATABASE_URL", ""))

    import startup
    from app.database import SessionLocal
    from app.models import (
        AccountSnapshot,
        AccountSyncJob,
        ApiKey,
        Brand,
        CustomerProfile,
        FacebookAd,
        FacebookAdSet,
        FacebookCampaign,
        GeneratedAd,
        InstallationState,
        MetaAdsConnection,
        Product,
        ProviderConnection,
        User,
        WinningAd,
        Workspace,
        WorkspaceAccount,
        WorkspaceAccountGrant,
        WorkspaceMembership,
    )
    from app.creatives.models import CreativeAsset
    from app.creatives.service import snapshot as build_creative_snapshot
    from app.delivery.config import DATASET
    from app.delivery.models import (
        AdInsight,
        DeliveryJob,
        DeliveryMutation,
        DeliverySettings,
        DeliverySync,
        ManagedAd,
    )
    from app.api.v1.uploads import UPLOAD_DIR
    from app.core.deps import _hash_api_key
    from app.core.security import get_password_hash
    from app.core.token_encryption import encrypt_token

    startup.bootstrap_database()
    render_demo_pngs(Path(UPLOAD_DIR))

    now = datetime.now(timezone.utc)
    owner_email = os.environ["ADMIN_EMAIL"]

    with SessionLocal.begin() as db:
        owner = db.query(User).filter(User.email == owner_email).one()
        owner.name = "Jordan Vance"

        # Clean prior synthetic rows if re-running idempotently
        db.query(AdInsight).delete()
        db.query(ManagedAd).delete()
        db.query(DeliveryMutation).delete()
        db.query(DeliveryJob).delete()
        db.query(DeliverySync).delete()
        db.query(CreativeAsset).delete()
        db.query(FacebookAd).delete()
        db.query(FacebookAdSet).delete()
        db.query(FacebookCampaign).delete()
        db.query(GeneratedAd).delete()
        db.query(WinningAd).delete()
        db.query(Product).delete()
        db.query(CustomerProfile).delete()
        db.query(Brand).delete()
        db.query(AccountSnapshot).delete()
        db.query(AccountSyncJob).delete()
        db.query(WorkspaceAccountGrant).delete()
        db.query(WorkspaceAccount).delete()
        db.query(WorkspaceMembership).delete()
        db.query(Workspace).delete()
        db.query(MetaAdsConnection).delete()
        db.query(ApiKey).delete()
        db.flush()

        # Installation & AI providers marked connected
        inst = db.query(InstallationState).filter(InstallationState.id == 1).one()
        inst.initialized = True
        inst.setup_status = "complete"
        inst.setup_step = "create"
        inst.worker_heartbeat_at = now - timedelta(seconds=12)

        for prov_name, hint in [("gemini", "8f42"), ("fal", "3c91")]:
            row = db.get(ProviderConnection, prov_name) or ProviderConnection(provider=prov_name)
            row.encrypted_key = encrypt_token(f"demo-{prov_name}-token-{hint}")
            row.key_hint = hint
            row.disabled = False
            row.status = "connected"
            row.status_message = "Verified and ready for generation"
            row.last_checked_at = now - timedelta(minutes=14)
            row.updated_by_user_id = owner.id
            db.add(row)

        # Teammates
        teammates = []
        for email, full_name, ws_role in [
            ("maya.buyer@example.com", "Maya Chen", "buyer"),
            ("alex.creative@example.com", "Alex Rivera", "creative_editor"),
        ]:
            u = db.query(User).filter(User.email == email).one_or_none()
            if not u:
                u = User(
                    email=email,
                    name=full_name,
                    hashed_password=get_password_hash(secrets.token_urlsafe(24)),
                    is_active=True,
                    is_superuser=False,
                )
                db.add(u)
                db.flush()
            teammates.append((u, ws_role))

        # Workspace + Meta connection + fresh snapshot
        ws = Workspace(name="Apex Performance Media", is_active=True)
        db.add(ws)
        db.flush()
        db.add(WorkspaceMembership(workspace_id=ws.id, user_id=owner.id, role="admin", is_active=True, version=1))
        for u, ws_role in teammates:
            db.add(WorkspaceMembership(workspace_id=ws.id, user_id=u.id, role=ws_role, is_active=True, version=1))

        meta_conn = MetaAdsConnection(
            user_id=owner.id,
            ad_account_id="act_104829104",
            account_name="Apex Direct Response · US",
            encrypted_access_token=encrypt_token("demo-meta-oauth-token"),
            access_token_expires_at=now + timedelta(days=45),
            is_active=True,
        )
        db.add(meta_conn)
        db.flush()

        ws_acc = WorkspaceAccount(
            workspace_id=ws.id,
            provider="meta",
            external_account_id="act_104829104",
            meta_connection_id=meta_conn.id,
            is_active=True,
        )
        db.add(ws_acc)
        db.flush()
        db.add(
            WorkspaceAccountGrant(
                workspace_id=ws.id,
                account_id=ws_acc.id,
                user_id=owner.id,
                can_sync=True,
                is_active=True,
                version=1,
            )
        )
        for u, ws_role in teammates:
            db.add(
                WorkspaceAccountGrant(
                    workspace_id=ws.id,
                    account_id=ws_acc.id,
                    user_id=u.id,
                    can_sync=(ws_role == "buyer"),
                    is_active=True,
                    version=1,
                )
            )
        db.flush()

        sync_job = AccountSyncJob(
            workspace_id=ws.id,
            account_id=ws_acc.id,
            resource="campaigns",
            requested_by_user_id=owner.id,
            membership_version=1,
            grant_version=1,
            connection_id=meta_conn.id,
            credential_owner_version=1,
            status="succeeded",
            attempts=1,
            pages_fetched=2,
            started_at=now - timedelta(minutes=9),
            completed_at=now - timedelta(minutes=8),
        )
        db.add(sync_job)
        db.flush()
        db.add(
            AccountSnapshot(
                workspace_id=ws.id,
                account_id=ws_acc.id,
                resource="campaigns",
                generation_id=sync_job.id,
                items=[
                    {"id": "1202149001", "name": "Apex Solar · Homeowners Q4 Scale", "status": "ACTIVE"},
                    {"id": "1202149002", "name": "Apex Solar · Utility Rate Spike UGC", "status": "ACTIVE"},
                    {"id": "1202149003", "name": "ClearPath · Smart Coverage Retargeting", "status": "ACTIVE"},
                ],
                last_success_at=now - timedelta(minutes=8),
            )
        )

        # Brands, Profiles, Products, Winning Ad Blueprints
        profile_homeowner = CustomerProfile(
            name="Suburban Homeowners 38–64",
            demographics="Homeowners in high-utility-rate zip codes, HHI $95k+",
            pain_points="Rising summer electric bills and confusing solar lease quotes",
            goals="Lock in predictable monthly energy costs with zero upfront cash",
        )
        profile_family = CustomerProfile(
            name="Growing Families · Coverage Shoppers",
            demographics="Parents aged 30–52 comparing term and supplemental plans",
            pain_points="Slow agent callbacks and opaque policy exclusions",
            goals="Compare clear coverage options in under two minutes",
        )
        db.add_all([profile_homeowner, profile_family])
        db.flush()

        brand_solar = Brand(
            name="Apex Home Solar",
            logo="/uploads/demo/creative_01.png",
            primary_color="#10B981",
            secondary_color="#0F172A",
            highlight_color="#34D399",
            voice="Direct, proof-driven homeowner savings advisor with transparent numbers.",
        )
        brand_solar.profiles.append(profile_homeowner)
        brand_coverage = Brand(
            name="ClearPath Coverage",
            logo="/uploads/demo/creative_02.png",
            primary_color="#3B82F6",
            secondary_color="#1E293B",
            highlight_color="#F59E0B",
            voice="Calm, plain-English protection specialist.",
        )
        brand_coverage.profiles.append(profile_family)
        brand_clinics = Brand(
            name="Velocity Wellness Clinics",
            logo="/uploads/demo/creative_03.png",
            primary_color="#8B5CF6",
            secondary_color="#18181B",
            highlight_color="#34D399",
            voice="Modern clinical performance and recovery experts.",
        )
        db.add_all([brand_solar, brand_coverage, brand_clinics])
        db.flush()

        prod_solar = Product(
            brand_id=brand_solar.id,
            name="Zero-Down Smart Solar + Battery Bundle",
            description="60-second roof & utility bill savings calculator with locked 25-year rate protection.",
            product_shots=["/uploads/demo/creative_01.png", "/uploads/demo/creative_05.png"],
            default_url="https://example.com/solar-savings-check",
        )
        prod_coverage = Product(
            brand_id=brand_coverage.id,
            name="Instant Family Protection Quote",
            description="Compare top-rated coverage tiers side by side with no medical exam.",
            product_shots=["/uploads/demo/creative_02.png"],
            default_url="https://example.com/instant-quote",
        )
        prod_clinic = Product(
            brand_id=brand_clinics.id,
            name="Metabolic & Recovery Baseline Assessment",
            description="45-minute biomarker and recovery consult.",
            product_shots=["/uploads/demo/creative_03.png"],
            default_url="https://example.com/book-assessment",
        )
        db.add_all([prod_solar, prod_coverage, prod_clinic])
        db.flush()

        templates = []
        for t_idx, (t_name, t_cat, t_style) in enumerate(
            [
                ("Founder Utility Bill Breakdown", "UGC Proof", "Founder Stat Callout"),
                ("Side-by-Side Rate Spike Comparison", "Comparison", "Split Metric Card"),
                ("60-Second Roof Calculator Walkthrough", "Product Demo", "Screen + Presenter"),
                ("Homeowner Testimonial Quote Card", "Social Proof", "Editorial Proof"),
            ],
            start=1,
        ):
            tpl = WinningAd(
                name=t_name,
                image_url=f"/uploads/demo/creative_{t_idx:02d}.png",
                notes="Top-quartile lead conversion blueprint with 3-second numeric hook.",
                tags="ugc,calculator,savings,homeowner",
                topic="Home Energy Savings",
                mood="Confident & transparent",
                category=t_cat,
                design_style=t_style,
                template_category=t_cat,
                blueprint_json={
                    "layout": "split_proof_header",
                    "hook_pattern": "3s_numeric_bill_delta",
                    "cta_block": "high_contrast_pill",
                    "recommended_ratios": ["1:1", "4:5", "9:16"],
                },
                blueprint_analyzed_at=now - timedelta(days=12),
            )
            db.add(tpl)
            templates.append(tpl)
        db.flush()

        # Delivery settings & healthy sync rows
        d_settings = db.get(DeliverySettings, 1) or DeliverySettings(id=1)
        d_settings.paused = False
        d_settings.imports_enabled = True
        d_settings.posting_heartbeat = now + timedelta(minutes=25)
        d_settings.sync_heartbeat = now + timedelta(minutes=25)
        db.add(d_settings)

        for sync_kind in ("status", "insights"):
            db.add(
                DeliverySync(
                    owner_id=owner.id,
                    account_id="act_104829104",
                    kind=sync_kind,
                    status="idle",
                    failures=0,
                    next_run_at=now + timedelta(minutes=25),
                    last_success_at=now - timedelta(minutes=6),
                    last_reconciled_at=now - timedelta(hours=2),
                )
            )

        # 3 Campaigns x 2 AdSets = 6 cohorts x 4 distinct video creatives = 24 creatives & managed ads
        campaign_specs = [
            ("Apex Solar · Homeowners Q4 Scale", "OUTCOME_LEADS", 45000, "1202149001"),
            ("Apex Solar · Utility Rate Spike UGC", "OUTCOME_LEADS", 38000, "1202149002"),
            ("ClearPath · High-Intent Quote Funnel", "OUTCOME_LEADS", 32000, "1202149003"),
        ]
        adsets: list[FacebookAdSet] = []
        for c_idx, (c_name, c_obj, c_budget, fb_cid) in enumerate(campaign_specs):
            camp = FacebookCampaign(
                created_by_id=owner.id,
                name=c_name,
                objective=c_obj,
                budget_type="DAILY",
                daily_budget=c_budget // 100,
                daily_budget_minor=c_budget,
                bid_strategy="LOWEST_COST_WITHOUT_CAP",
                status="ACTIVE",
                fb_campaign_id=fb_cid,
            )
            db.add(camp)
            db.flush()
            for s_idx, geo_label in enumerate(["Sunbelt Homeowners 38-64", "High-Utility-Rate Metro Broad"], start=1):
                fb_asid = f"2385910{c_idx * 2 + s_idx:03d}"
                adset = FacebookAdSet(
                    created_by_id=owner.id,
                    campaign_id=camp.id,
                    name=f"{geo_label} · Set 0{s_idx}",
                    optimization_goal="LEAD_GENERATION",
                    daily_budget=200,
                    daily_budget_minor=20000,
                    bid_strategy="LOWEST_COST_WITHOUT_CAP",
                    targeting={"geo_locations": {"countries": ["US"]}, "age_min": 35, "age_max": 65},
                    status="ACTIVE",
                    fb_adset_id=fb_asid,
                )
                db.add(adset)
                adsets.append(adset)
        db.flush()

        variant_profiles = [
            {
                "slot": 0,
                "label": "Founder UGC · 3s Utility Bill Stat",
                "talent_type": "single_presenter",
                "talent_gender": "male",
                "background": "sunlit residential driveway with solar roof",
                "camera_angle": "eye_level_handheld",
                "lighting": "natural_daylight",
                "composition": "presenter_with_top_stat_bar",
                "color_scheme": "emerald_high_contrast",
                "visual_style": "founder_ugc",
                "messaging_angle": "38_percent_bill_reduction_proof",
                "custom_tags": {
                    "hook_style": "3s_utility_bill_stat",
                    "creator_format": "founder_ugc",
                    "offer_frame": "zero_down_calculator",
                },
                "daily_impressions": 3850,
                "daily_clicks": 138,
                "daily_outbound": 102,
                "daily_spend": Decimal("92.40"),
                "daily_leads": 6,
                "daily_3s": 1690,
                "daily_thruplay": 695,
                "daily_eng": 214,
                "ranking": "ABOVE_AVERAGE",
            },
            {
                "slot": 1,
                "label": "Studio Product Demo · Roof Map",
                "talent_type": "voiceover",
                "talent_gender": "female",
                "background": "dark studio UI screen capture",
                "camera_angle": "screen_recording",
                "lighting": "studio_softbox",
                "composition": "centered_ui_frame",
                "color_scheme": "navy_slate",
                "visual_style": "studio_product_demo",
                "messaging_angle": "roof_shade_mapping_walkthrough",
                "custom_tags": {
                    "hook_style": "question_opener",
                    "creator_format": "screen_demo",
                    "offer_frame": "free_roof_report",
                },
                "daily_impressions": 2200,
                "daily_clicks": 44,
                "daily_outbound": 31,
                "daily_spend": Decimal("64.20"),
                "daily_leads": 2,
                "daily_3s": 610,
                "daily_thruplay": 148,
                "daily_eng": 64,
                "ranking": "AVERAGE",
            },
            {
                "slot": 2,
                "label": "Split Rate Card · Utility Comparison",
                "talent_type": "none",
                "talent_gender": None,
                "background": "split graphic comparison board",
                "camera_angle": "flat_motion_graphic",
                "lighting": "high_key_graphic",
                "composition": "two_column_comparison",
                "color_scheme": "amber_charcoal",
                "visual_style": "motion_comparison_card",
                "messaging_angle": "utility_rate_hike_timeline",
                "custom_tags": {
                    "hook_style": "headline_bumper",
                    "creator_format": "motion_graphic",
                    "offer_frame": "rate_lock_guide",
                },
                "daily_impressions": 1980,
                "daily_clicks": 33,
                "daily_outbound": 23,
                "daily_spend": Decimal("61.50"),
                "daily_leads": 1,
                "daily_3s": 465,
                "daily_thruplay": 96,
                "daily_eng": 48,
                "ranking": "AVERAGE",
            },
            {
                "slot": 3,
                "label": "Lifestyle B-Roll · Drone Roof Montage",
                "talent_type": "multiple_presenters",
                "talent_gender": "mixed",
                "background": "suburban neighborhood aerials",
                "camera_angle": "wide_aerial_pan",
                "lighting": "golden_hour",
                "composition": "cinematic_wide",
                "color_scheme": "warm_gold",
                "visual_style": "cinematic_broll",
                "messaging_angle": "clean_energy_independence",
                "custom_tags": {
                    "hook_style": "logo_bumper",
                    "creator_format": "cinematic_broll",
                    "offer_frame": "general_consultation",
                },
                "daily_impressions": 1840,
                "daily_clicks": 26,
                "daily_outbound": 17,
                "daily_spend": Decimal("59.10"),
                "daily_leads": 1,
                "daily_3s": 370,
                "daily_thruplay": 68,
                "daily_eng": 35,
                "ranking": "BELOW_AVERAGE_35",
            },
        ]

        first_winner_fb_ad_id = None
        for cohort_idx, adset in enumerate(adsets):
            use_brand = brand_coverage if cohort_idx >= 4 else brand_solar
            use_prod = prod_coverage if cohort_idx >= 4 else prod_solar
            for vp in variant_profiles:
                global_idx = cohort_idx * 4 + vp["slot"] + 1
                img_path = f"/uploads/demo/creative_{global_idx:02d}.png"
                vid_path = f"/uploads/demo/creative_{global_idx:02d}.mp4"
                tpl = templates[(cohort_idx % 2) if vp["slot"] == 0 else (vp["slot"] % len(templates))]

                gen_ad = GeneratedAd(
                    created_by_id=owner.id,
                    brand_id=use_brand.id,
                    product_id=use_prod.id,
                    template_id=tpl.id,
                    image_url=img_path,
                    video_url=vid_path,
                    thumbnail_url=img_path,
                    media_type="video",
                    headline=f"{vp['label']} · V{cohort_idx + 1}",
                    body="See how much your roof can save before next month's utility peak rate.",
                    cta="LEARN_MORE",
                    size_name="Feed 4:5 Video",
                    dimensions="1080x1350",
                    prompt="Direct-response homeowner savings video creative with clear 3-second stat hook.",
                    ad_bundle_id=f"bundle-q4-{cohort_idx + 1:02d}",
                    generation_context={
                        "template_id": tpl.id,
                        "brand_id": use_brand.id,
                        "product_id": use_prod.id,
                    },
                )
                db.add(gen_ad)
                db.flush()

                winner_scenes = [
                    ("front_porch_daylight", "handheld_selfie", "morning_sunlight", "upper_stat_overlay", "emerald_slate"),
                    ("kitchen_counter_bill", "over_shoulder_bill", "warm_indoor_window", "bill_closeup_split", "slate_white"),
                    ("garage_battery_wall", "walk_and_talk", "bright_garage_led", "presenter_left_third", "charcoal_green"),
                ]
                sc_bg, sc_cam, sc_light, sc_comp, sc_col = (
                    winner_scenes[cohort_idx % len(winner_scenes)]
                    if vp["slot"] == 0
                    else (vp["background"], vp["camera_angle"], vp["lighting"], vp["composition"], vp["color_scheme"])
                )
                metadata_dict = {
                    "talent_type": "single_presenter" if (vp["slot"] == 0 and cohort_idx < 4) else ("multiple_presenters" if vp["slot"] == 0 else vp["talent_type"]),
                    "talent_gender": "female" if (vp["slot"] == 0 and cohort_idx % 2 == 1) else vp["talent_gender"],
                    "background": sc_bg,
                    "camera_angle": sc_cam,
                    "lighting": sc_light,
                    "composition": sc_comp,
                    "color_scheme": sc_col,
                    "visual_style": vp["visual_style"],
                    "messaging_angle": f"{vp['messaging_angle']}_v{(cohort_idx % 3) + 1}" if vp["slot"] == 0 else vp["messaging_angle"],
                }
                custom_tags = (
                    {
                        "hook_style": "3s_utility_bill_stat",
                        "offer_frame": "zero_down_calculator" if cohort_idx % 2 == 0 else "locked_rate_estimate",
                    }
                    if vp["slot"] == 0
                    else vp["custom_tags"]
                )
                asset = CreativeAsset(
                    generated_ad_id=gen_ad.id,
                    source_type="system_generated" if global_idx <= 20 else "external_upload",
                    created_by_id=owner.id,
                    registered_by_id=owner.id,
                    name=f"{use_brand.name} · {vp['label']} #{cohort_idx + 1}",
                    media_url=vid_path,
                    media_type="video",
                    thumbnail_url=img_path,
                    generation_context={
                        "generated_ad_id": gen_ad.id,
                        "template_id": tpl.id,
                        "brand_id": use_brand.id,
                        "product_id": use_prod.id,
                    },
                    metadata_values=metadata_dict,
                    custom_tags=custom_tags,
                    metadata_revision=2,
                    analysis_status="ready",
                    analysis_model="gemini-2.5-flash",
                    analyzed_by_id=owner.id,
                    analyzed_at=now - timedelta(days=15),
                )
                db.add(asset)
                db.flush()
                snap = build_creative_snapshot(asset)

                fb_ad_id = f"6509210{global_idx:03d}"
                fb_creative_id = f"8804120{global_idx:03d}"
                if vp["slot"] == 0 and first_winner_fb_ad_id is None:
                    first_winner_fb_ad_id = fb_ad_id

                fb_ad = FacebookAd(
                    created_by_id=owner.id,
                    adset_id=adset.id,
                    name=f"{vp['label']} · Ad {global_idx:02d}",
                    creative_name=asset.name,
                    image_url=img_path,
                    video_url=vid_path,
                    thumbnail_url=img_path,
                    media_type="video",
                    bodies=[gen_ad.body],
                    headlines=[gen_ad.headline],
                    description="60-second savings check",
                    cta="LEARN_MORE",
                    website_url=use_prod.default_url,
                    status="ACTIVE",
                    fb_ad_id=fb_ad_id,
                    fb_creative_id=fb_creative_id,
                )
                db.add(fb_ad)
                db.flush()

                is_adopted = cohort_idx == 5
                job = None
                if not is_adopted:
                    req_key = f"demo-launch-{global_idx:03d}"
                    job = DeliveryJob(
                        owner_id=owner.id,
                        creative_asset_id=asset.id,
                        creative_snapshot=snap,
                        request_key=req_key,
                        request_hash=hashlib.sha256(req_key.encode()).hexdigest(),
                        account_id="act_104829104",
                        name=fb_ad.name,
                        kind="ad",
                        status="succeeded",
                        stage="done",
                        payload={"adset_id": adset.fb_adset_id, "status": "PAUSED"},
                        results={"fb_ad_id": fb_ad_id, "fb_creative_id": fb_creative_id},
                        generated_ad_id=gen_ad.id,
                        post_started_at=now - timedelta(days=16, minutes=global_idx),
                        finished_at=now - timedelta(days=16, minutes=max(0, global_idx - 1)),
                    )
                    db.add(job)
                    db.flush()

                managed = ManagedAd(
                    job_id=job.id if job else None,
                    source_kind="external_adopted" if is_adopted else "delivery_queue",
                    owner_id=owner.id,
                    creative_asset_id=asset.id,
                    creative_snapshot=snap,
                    binding_revision=1,
                    linked_by_id=owner.id,
                    linked_at=now - timedelta(days=15),
                    account_id="act_104829104",
                    fb_ad_id=fb_ad_id,
                    fb_adset_id=adset.fb_adset_id,
                    fb_creative_id=fb_creative_id,
                    local_ad_id=fb_ad.id,
                    generated_ad_id=gen_ad.id,
                    name=fb_ad.name,
                    effective_status="ACTIVE",
                    status_synced_at=now - timedelta(minutes=6),
                )
                db.add(managed)
                db.flush()

                # 13 days of mature insights (today - 15 .. today - 3)
                jitter = Decimal(str(1 + ((cohort_idx + vp["slot"]) % 3) * 0.04))
                for day_offset in range(3, 16):
                    r_date = (now - timedelta(days=day_offset)).date()
                    imp = int(vp["daily_impressions"] * float(jitter))
                    clk = int(vp["daily_clicks"] * float(jitter))
                    out_clk = int(vp["daily_outbound"] * float(jitter))
                    spend = (vp["daily_spend"] * jitter).quantize(Decimal("0.01"))
                    leads = vp["daily_leads"] + (1 if (vp["slot"] == 0 and day_offset % 2 == 0) else 0)
                    v3s = int(vp["daily_3s"] * float(jitter))
                    thru = int(vp["daily_thruplay"] * float(jitter))
                    eng = int(vp["daily_eng"] * float(jitter))

                    db.add(
                        AdInsight(
                            managed_ad_id=managed.id,
                            report_date=r_date,
                            dataset=DATASET,
                            currency="USD",
                            account_timezone="America/Los_Angeles",
                            impressions=imp,
                            clicks=clk,
                            spend=spend,
                            actions=[
                                {"action_type": "offsite_conversion.fb_pixel_lead", "value": str(leads)},
                                {"action_type": "lead", "value": str(leads)},
                                {"action_type": "link_click", "value": str(out_clk)},
                                {"action_type": "video_view", "value": str(v3s)},
                                {"action_type": "post_engagement", "value": str(eng)},
                            ],
                            action_values=[
                                {
                                    "action_type": "offsite_conversion.fb_pixel_lead",
                                    "value": str(leads * 145),
                                }
                            ],
                            extra_metrics={
                                "outbound_clicks": [{"action_type": "outbound_click", "value": str(out_clk)}],
                                "video_thruplay_watched_actions": [
                                    {"action_type": "video_view", "value": str(thru)}
                                ],
                                "video_p25_watched_actions": [
                                    {"action_type": "video_view", "value": str(int(v3s * 0.82))}
                                ],
                                "video_p50_watched_actions": [
                                    {"action_type": "video_view", "value": str(int(v3s * 0.61))}
                                ],
                                "video_p75_watched_actions": [
                                    {"action_type": "video_view", "value": str(int(thru * 1.08))}
                                ],
                                "video_p95_watched_actions": [
                                    {"action_type": "video_view", "value": str(int(thru * 0.88))}
                                ],
                                "video_p100_watched_actions": [
                                    {"action_type": "video_view", "value": str(int(thru * 0.79))}
                                ],
                                "video_avg_time_watched_actions": [
                                    {"action_type": "video_view", "value": "14.2" if vp["slot"] == 0 else "6.4"}
                                ],
                                "quality_ranking": vp["ranking"],
                                "engagement_rate_ranking": vp["ranking"],
                                "conversion_rate_ranking": vp["ranking"],
                            },
                            imported_at=now - timedelta(minutes=6),
                        )
                    )

        # Audit trail mutations (human + guarded AI agent within 50% budget cap)
        for m_key, obj_type, obj_id, action, prev_b, new_b, prev_s, new_s, reason in [
            (
                "agent-scale-set-01",
                "adset",
                adsets[0].fb_adset_id,
                "budget_update",
                16000,
                20000,
                None,
                None,
                "Claude media-buying agent scaled +25% (inside 50% guardrail) after Founder UGC hit $17.10 CPA.",
            ),
            (
                "buyer-activate-winner-01",
                "ad",
                first_winner_fb_ad_id or "6509210001",
                "status_update",
                None,
                None,
                "PAUSED",
                "ACTIVE",
                "Human media buyer reviewed paused launch creative and activated after QA check.",
            ),
        ]:
            db.add(
                DeliveryMutation(
                    platform="meta",
                    owner_id=owner.id,
                    actor_id=owner.id,
                    account_id="act_104829104",
                    object_type=obj_type,
                    object_id=obj_id,
                    action=action,
                    status="confirmed",
                    request_key=m_key,
                    request_hash=hashlib.sha256(m_key.encode()).hexdigest(),
                    previous_status=prev_s,
                    new_status=new_s,
                    previous_budget_minor=prev_b,
                    new_budget_minor=new_b,
                    reason=reason,
                    response_payload={"success": True},
                    created_at=now - timedelta(hours=3),
                )
            )

        # Scoped API keys for human + AI agent workflows
        for key_name, prefix_tag, scopes, used_mins_ago in [
            (
                "claude-media-buyer-agent",
                "bw_live_agnt9x2k",
                ["platform:read", "platform:write"],
                4,
            ),
            (
                "creative-pattern-analyst",
                "bw_live_read4m8p",
                ["platform:read"],
                19,
            ),
            (
                "nightly-telemetry-monitor",
                "bw_live_diag7v3n",
                ["telemetry:read", "feedback:write"],
                42,
            ),
        ]:
            raw_token = prefix_tag + secrets.token_urlsafe(24)
            db.add(
                ApiKey(
                    name=key_name,
                    key_hash=_hash_api_key(raw_token),
                    key_prefix=raw_token[:16],
                    scopes=scopes,
                    created_by_user_id=owner.id,
                    created_at=now - timedelta(days=14),
                    last_used_at=now - timedelta(minutes=used_mins_ago),
                    expires_at=now + timedelta(days=76),
                )
            )

    return {
        "seeded": True,
        "campaigns": 3,
        "adsets": 6,
        "creatives": 24,
        "managed_ads": 24,
    }


if __name__ == "__main__":
    summary = seed()
    print(json.dumps(summary))
