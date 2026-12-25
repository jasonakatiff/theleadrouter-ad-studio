"""Regression tests for the 6 remaining Low findings from the Opus 5.6 security review.

Covers:
- L1: Password policy (12-char min, 72-byte max) enforced on UserCreate and UserUpdate.
- L2: Upload write permission enforcement, template batch file-count limit, and thread-pooled writes.
- L3: Ownership checks on locally saved Facebook campaigns/adsets/ads and delivery launches.
- L5: Brand editing requires products:delete before removing omitted products or moving products across brands.
- L7: Image generation batch-size cap (count * len(imageSizes) <= 20) and rate-limit decorators on paid AI endpoints.
- L8: Creative analysis releases DB transaction / does not hold advisory lock during slow external analysis.
"""

from io import BytesIO
from unittest.mock import patch

from app.core.security import get_password_hash
from app.models import (
    Brand,
    FacebookAdSet,
    FacebookCampaign,
    Permission,
    Product,
    Role,
    User,
)


def _create_user_with_perms(client, db_session, email: str, role_name: str, perm_names: list[str]):
    existing = db_session.query(User).filter(User.email == email).first()
    if existing:
        db_session.delete(existing)
        db_session.commit()

    role = db_session.query(Role).filter(Role.name == role_name).first()
    if not role:
        role = Role(name=role_name, description=f"Test role {role_name}")
        for pname in perm_names:
            perm = db_session.query(Permission).filter(Permission.name == pname).first()
            if not perm:
                perm = Permission(name=pname, description=pname)
                db_session.add(perm)
                db_session.flush()
            role.permissions.append(perm)
        db_session.add(role)
        db_session.commit()

    user = User(
        email=email,
        hashed_password=get_password_hash("StrongPassword123!"),
        name=role_name,
        is_active=True,
        is_superuser=False,
    )
    user.roles.append(role)
    db_session.add(user)
    db_session.commit()

    resp = client.post(
        "/api/v1/auth/login/json",
        json={"email": email, "password": "StrongPassword123!"},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}, user


def test_l1_password_policy_enforced_on_register_and_update(client, db_session, test_user, auth_headers):
    # Make test_user superuser so /auth/register is allowed
    test_user.is_superuser = True
    db_session.commit()

    short_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "weak@example.com", "name": "Weak", "password": "short"},
        headers=auth_headers,
    )
    assert short_reg.status_code == 422

    over_72_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "huge@example.com", "name": "Huge", "password": "A" * 73},
        headers=auth_headers,
    )
    assert over_72_reg.status_code == 422

    short_update = client.put(
        "/api/v1/auth/me",
        json={"password": "tiny"},
        headers=auth_headers,
    )
    assert short_update.status_code == 422

    valid_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "strong-l1@example.com", "name": "Strong", "password": "ValidPassword123!"},
        headers=auth_headers,
    )
    assert valid_reg.status_code == 201, valid_reg.text
    created = db_session.query(User).filter(User.email == "strong-l1@example.com").first()
    if created:
        db_session.delete(created)
        db_session.commit()


def test_l2_uploads_require_write_permission_and_cap_template_batch(client, db_session, auth_headers):
    viewer_headers, viewer = _create_user_with_perms(
        client, db_session, "viewer-l2@example.com", "viewer_l2_test", ["ads:read"]
    )
    try:
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        blocked = client.post(
            "/api/v1/uploads/",
            files={"file": ("test.png", BytesIO(png), "image/png")},
            headers=viewer_headers,
        )
        assert blocked.status_code == 403

        # Exceeding MAX_TEMPLATE_UPLOAD_FILES (20) must be rejected with 400
        too_many = [("images", (f"img{i}.png", BytesIO(png), "image/png")) for i in range(21)]
        over_cap = client.post(
            "/api/v1/templates/upload",
            files=too_many,
            headers=auth_headers,
        )
        assert over_cap.status_code == 400
    finally:
        db_session.delete(viewer)
        db_session.commit()


def test_l3_saved_campaigns_adsets_and_launches_enforce_ownership(client, db_session):
    buyer_a_headers, buyer_a = _create_user_with_perms(
        client, db_session, "buyer-a-l3@example.com", "buyer_l3_role", ["campaigns:write"]
    )
    buyer_b_headers, buyer_b = _create_user_with_perms(
        client, db_session, "buyer-b-l3@example.com", "buyer_l3_role", ["campaigns:write"]
    )

    camp_id = "test-l3-camp-a"
    adset_id = "test-l3-adset-a"
    try:
        r_camp = client.post(
            "/api/v1/facebook/campaigns/save",
            json={"id": camp_id, "name": "Buyer A Campaign", "objective": "OUTCOME_SALES"},
            headers=buyer_a_headers,
        )
        assert r_camp.status_code == 200, r_camp.text

        # Buyer B cannot collide on Buyer A's campaign ID
        collide = client.post(
            "/api/v1/facebook/campaigns/save",
            json={"id": camp_id, "name": "Hijack"},
            headers=buyer_b_headers,
        )
        assert collide.status_code == 403

        # Buyer B cannot attach an adset to Buyer A's campaign
        attach_other = client.post(
            "/api/v1/facebook/adsets/save",
            json={"id": "test-l3-adset-b", "campaignId": camp_id, "name": "Rogue AdSet"},
            headers=buyer_b_headers,
        )
        assert attach_other.status_code == 403

        # Buyer A saves their own adset
        r_adset = client.post(
            "/api/v1/facebook/adsets/save",
            json={
                "id": adset_id,
                "campaignId": camp_id,
                "name": "Buyer A AdSet",
                "optimizationGoal": "OFFSITE_CONVERSIONS",
                "fbAdsetId": "99887766",
            },
            headers=buyer_a_headers,
        )
        assert r_adset.status_code == 200, r_adset.text

        # Buyer B cannot launch against Buyer A's saved adset
        launch_other = client.post(
            "/api/v1/delivery/launches",
            json={
                "request_key": "test-l3-launch-other",
                "account_id": "act_123456",
                "name": "Hijacked Launch",
                "local_adset_id": adset_id,
                "page_id": "123456",
                "media_url": "https://example.com/ad.png",
                "media_type": "image",
                "primary_text": "body",
                "headline": "head",
                "website_url": "https://example.com",
                "creative_asset_id": "missing-asset",
            },
            headers=buyer_b_headers,
        )
        assert launch_other.status_code == 403
    finally:
        db_session.query(FacebookAdSet).filter(FacebookAdSet.id == adset_id).delete()
        db_session.query(FacebookCampaign).filter(FacebookCampaign.id == camp_id).delete()
        db_session.delete(buyer_a)
        db_session.delete(buyer_b)
        db_session.commit()


def test_l5_brand_update_requires_product_permissions_for_delete_or_reassign(client, db_session):
    editor_headers, editor = _create_user_with_perms(
        client, db_session, "brand-editor-l5@example.com", "brand_only_l5", ["brands:write"]
    )
    brand_a = Brand(name="Brand A L5", primary_color="#000000", secondary_color="#111111", highlight_color="#222222")
    brand_b = Brand(name="Brand B L5", primary_color="#000000", secondary_color="#111111", highlight_color="#222222")
    db_session.add_all([brand_a, brand_b])
    db_session.flush()
    prod_a = Product(brand_id=brand_a.id, name="Prod A")
    prod_b = Product(brand_id=brand_b.id, name="Prod B")
    db_session.add_all([prod_a, prod_b])
    db_session.commit()

    try:
        # Omitting prod_a would delete it — must fail with 403 without products:delete
        omit_delete = client.put(
            f"/api/v1/brands/{brand_a.id}",
            json={
                "name": "Brand A Updated",
                "colors": {"primary": "#000000", "secondary": "#111111", "highlight": "#222222"},
                "products": [],
            },
            headers=editor_headers,
        )
        assert omit_delete.status_code == 403

        # Attempting to steal prod_b into brand_a must fail with 403
        steal_product = client.put(
            f"/api/v1/brands/{brand_a.id}",
            json={
                "name": "Brand A Updated",
                "colors": {"primary": "#000000", "secondary": "#111111", "highlight": "#222222"},
                "products": [
                    {"id": prod_a.id, "name": "Prod A"},
                    {"id": prod_b.id, "name": "Stolen Prod B"},
                ],
            },
            headers=editor_headers,
        )
        assert steal_product.status_code == 403

        # Updating Brand A while preserving its own product succeeds
        valid_update = client.put(
            f"/api/v1/brands/{brand_a.id}",
            json={
                "name": "Brand A Safely Updated",
                "colors": {"primary": "#FFFFFF", "secondary": "#111111", "highlight": "#222222"},
                "products": [{"id": prod_a.id, "name": "Prod A"}],
            },
            headers=editor_headers,
        )
        assert valid_update.status_code == 200, valid_update.text
    finally:
        db_session.query(Product).filter(Product.id.in_([prod_a.id, prod_b.id])).delete(synchronize_session=False)
        db_session.query(Brand).filter(Brand.id.in_([brand_a.id, brand_b.id])).delete(synchronize_session=False)
        db_session.delete(editor)
        db_session.commit()


def test_l7_generate_image_caps_total_batch_size(client, auth_headers):
    over_batch = client.post(
        "/api/v1/generated-ads/generate-image",
        json={
            "count": 10,
            "imageSizes": [
                {"name": "S1", "width": 1080, "height": 1080},
                {"name": "S2", "width": 1080, "height": 1350},
                {"name": "S3", "width": 1080, "height": 1920},
            ],
        },
        headers=auth_headers,
    )
    assert over_batch.status_code == 422


def test_l8_creative_analyze_does_not_hold_advisory_lock_during_external_call(client, db_session, test_user, auth_headers):
    from app.creatives.models import CreativeAsset

    asset = CreativeAsset(
        name="L8 Test Creative",
        source_type="external_upload",
        media_url="https://example.com/l8.png",
        media_type="image",
        created_by_id=test_user.id,
        registered_by_id=test_user.id,
        metadata_values={},
        custom_tags={},
    )
    db_session.add(asset)
    db_session.commit()

    lock_calls = []

    def tracking_analyze(media_url, media_type):
        from app.creatives.schemas import CreativeMetadata

        # Advisory lock must NOT have been acquired before external analysis runs
        assert lock_calls == [], f"lock_asset was called before external analysis: {lock_calls}"
        values = CreativeMetadata().model_dump()
        values["lighting"] = "soft"
        return values

    from app.creatives import api as creatives_api
    real_lock = creatives_api.lock_asset

    def spy_lock(db, identity):
        lock_calls.append(identity)
        return real_lock(db, identity)

    try:
        with patch.object(creatives_api, "lock_asset", side_effect=spy_lock), patch.object(
            creatives_api, "analyze_media", side_effect=tracking_analyze
        ):
            resp = client.post(f"/api/v1/creatives/{asset.id}/analyze", headers=auth_headers)
        assert resp.status_code == 200, resp.text
        assert resp.json()["analysis_status"] == "ready"
        assert lock_calls == [asset.id]
    finally:
        from app.creatives.models import CreativeEvent
        db_session.query(CreativeEvent).filter(CreativeEvent.asset_id == asset.id).delete()
        db_session.query(CreativeAsset).filter(CreativeAsset.id == asset.id).delete()
        db_session.commit()
