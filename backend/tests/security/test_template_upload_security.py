"""Security regression tests for POST /api/v1/templates/upload and /uploads headers."""

from io import BytesIO
import uuid

import pytest
from fastapi import status

from app.api.v1 import templates as templates_module
from app.api.v1 import uploads as uploads_module
from app.core.security import get_password_hash
from app.models import Permission, RefreshToken, Role, User, WinningAd

VALID_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00"
    b"\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)
VALID_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
VALID_GIF = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
VALID_WEBP = b"RIFF\x18\x00\x00\x00WEBPVP8 \x0c\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"


def _create_user_headers(client, db_session, *, email: str, role_name: str, with_write: bool):
    existing = db_session.query(User).filter(User.email == email).first()
    if existing:
        db_session.query(RefreshToken).filter(RefreshToken.user_id == existing.id).delete()
        db_session.delete(existing)
        db_session.commit()

    role = db_session.query(Role).filter(Role.name == role_name).first()
    if not role:
        role = Role(name=role_name, description=f"Test role {role_name}")
        db_session.add(role)
        db_session.commit()

    if with_write:
        perm = db_session.query(Permission).filter(Permission.name == "templates:write").first()
        if not perm:
            perm = Permission(name="templates:write", description="Create and edit templates")
            db_session.add(perm)
            db_session.commit()
        if perm not in role.permissions:
            role.permissions.append(perm)
            db_session.commit()

    user = User(
        email=email,
        hashed_password=get_password_hash("TestPass123!"),
        name=role_name,
        is_active=True,
    )
    user.roles.append(role)
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    login = client.post(
        "/api/v1/auth/login/json",
        json={"email": email, "password": "TestPass123!"},
    )
    assert login.status_code == status.HTTP_200_OK
    return user, {"Authorization": f"Bearer {login.json()['access_token']}"}


def _cleanup_user(db_session, email: str):
    user = db_session.query(User).filter(User.email == email).first()
    if user:
        db_session.query(RefreshToken).filter(RefreshToken.user_id == user.id).delete()
        db_session.delete(user)
        db_session.commit()


@pytest.fixture
def template_editor_headers(client, db_session):
    email = f"test-template-editor-{uuid.uuid4().hex[:8]}@example.com"
    role_name = f"test_template_editor_{uuid.uuid4().hex[:8]}"
    _, headers = _create_user_headers(
        client, db_session, email=email, role_name=role_name, with_write=True
    )
    try:
        yield headers
    finally:
        _cleanup_user(db_session, email)
        role = db_session.query(Role).filter(Role.name == role_name).first()
        if role:
            db_session.delete(role)
            db_session.commit()


@pytest.fixture
def template_viewer_headers(client, db_session):
    email = f"test-template-viewer-{uuid.uuid4().hex[:8]}@example.com"
    role_name = f"test_template_viewer_{uuid.uuid4().hex[:8]}"
    _, headers = _create_user_headers(
        client, db_session, email=email, role_name=role_name, with_write=False
    )
    try:
        yield headers
    finally:
        _cleanup_user(db_session, email)
        role = db_session.query(Role).filter(Role.name == role_name).first()
        if role:
            db_session.delete(role)
            db_session.commit()


class TestTemplateUploadSecurity:
    """Regression tests for POST /api/v1/templates/upload."""

    @pytest.mark.parametrize(
        "filename,data,content_type",
        [
            ("payload.html", b"<script src='/uploads/x.js'></script>", "text/html"),
            ("payload.js", b"alert(localStorage.getItem('accessToken'))", "application/javascript"),
            ("payload.svg", b"<svg xmlns='http://www.w3.org/2000/svg' onload='alert(1)'></svg>", "image/svg+xml"),
            ("shell.png.html", b"<!doctype html><script>alert(1)</script>", "text/html"),
            ("disguised.png", b"<html>not a png</html>", "image/png"),
            ("disguised.jpg", b"<script>alert(1)</script>", "image/jpeg"),
            ("disguised.gif", b"not a gif", "image/gif"),
            ("disguised.webp", b"RIFF\x18\x00\x00\x00AVI \x00\x00\x00\x00", "image/webp"),
            ("nullbyte.png\x00.html", VALID_PNG, "image/png"),
            ("empty.png", b"", "image/png"),
        ],
    )
    def test_rejects_non_image_and_disguised_uploads(
        self, client, db_session, template_editor_headers, tmp_path, monkeypatch, filename, data, content_type
    ):
        monkeypatch.setattr(templates_module, "UPLOAD_DIR", tmp_path)
        before_count = db_session.query(WinningAd).count()

        response = client.post(
            "/api/v1/templates/upload",
            files=[("images", (filename, BytesIO(data), content_type))],
            headers=template_editor_headers,
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert list(tmp_path.iterdir()) == []
        assert db_session.query(WinningAd).count() == before_count

    def test_rejects_oversized_template_upload(
        self, client, db_session, template_editor_headers, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(templates_module, "UPLOAD_DIR", tmp_path)
        before_count = db_session.query(WinningAd).count()
        oversized = VALID_PNG + (b"\x00" * (uploads_module.MAX_IMAGE_SIZE + 1 - len(VALID_PNG)))

        response = client.post(
            "/api/v1/templates/upload",
            files=[("images", ("huge.png", BytesIO(oversized), "image/png"))],
            headers=template_editor_headers,
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert list(tmp_path.iterdir()) == []
        assert db_session.query(WinningAd).count() == before_count

    def test_atomic_batch_validation_writes_nothing_on_partial_failure(
        self, client, db_session, template_editor_headers, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(templates_module, "UPLOAD_DIR", tmp_path)
        before_count = db_session.query(WinningAd).count()

        response = client.post(
            "/api/v1/templates/upload",
            files=[
                ("images", ("valid.png", BytesIO(VALID_PNG), "image/png")),
                ("images", ("payload.html", BytesIO(b"<script>alert(1)</script>"), "text/html")),
            ],
            headers=template_editor_headers,
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert list(tmp_path.iterdir()) == []
        assert db_session.query(WinningAd).count() == before_count

    @pytest.mark.parametrize(
        "raw_filename,expected_name,expected_ext,payload,mime",
        [
            ("../../evil.png", "evil.png", ".png", VALID_PNG, "image/png"),
            ("a/../../evil.png", "evil.png", ".png", VALID_PNG, "image/png"),
            ("subdir/cover.PNG", "cover.PNG", ".png", VALID_PNG, "image/png"),
            ("folder\\nested\\photo.JPG", "photo.JPG", ".jpg", VALID_JPEG, "image/jpeg"),
        ],
    )
    def test_sanitizes_traversal_and_nested_filenames_to_uuid(
        self,
        client,
        db_session,
        template_editor_headers,
        tmp_path,
        monkeypatch,
        raw_filename,
        expected_name,
        expected_ext,
        payload,
        mime,
    ):
        monkeypatch.setattr(templates_module, "UPLOAD_DIR", tmp_path)
        created_ids = []
        try:
            response = client.post(
                "/api/v1/templates/upload",
                files=[("images", (raw_filename, BytesIO(payload), mime))],
                headers=template_editor_headers,
            )

            assert response.status_code == status.HTTP_200_OK
            ads = response.json()["ads"]
            assert len(ads) == 1
            ad = ads[0]
            created_ids.append(ad["id"])

            assert ad["name"] == expected_name
            assert ad["filename"].startswith("template_")
            assert ad["filename"].endswith(expected_ext)
            assert ".." not in ad["filename"]
            assert "/" not in ad["filename"]
            assert "\\" not in ad["filename"]
            assert ad["image_url"] == f"/uploads/{ad['filename']}"

            written = (tmp_path / ad["filename"]).resolve()
            assert written.parent == tmp_path.resolve()
            assert written.read_bytes() == payload
        finally:
            for ad_id in created_ids:
                row = db_session.get(WinningAd, ad_id)
                if row:
                    db_session.delete(row)
            db_session.commit()

    @pytest.mark.parametrize(
        "filename,payload,mime,expected_ext",
        [
            ("sample.png", VALID_PNG, "image/png", ".png"),
            ("sample.jpg", VALID_JPEG, "image/jpeg", ".jpg"),
            ("sample.jpeg", VALID_JPEG, "image/jpeg", ".jpeg"),
            ("sample.gif", VALID_GIF, "image/gif", ".gif"),
            ("sample.webp", VALID_WEBP, "image/webp", ".webp"),
        ],
    )
    def test_accepts_all_allowed_image_formats(
        self, client, db_session, template_editor_headers, tmp_path, monkeypatch, filename, payload, mime, expected_ext
    ):
        monkeypatch.setattr(templates_module, "UPLOAD_DIR", tmp_path)
        created_ids = []
        try:
            response = client.post(
                "/api/v1/templates/upload",
                files=[("images", (filename, BytesIO(payload), mime))],
                headers=template_editor_headers,
            )
            assert response.status_code == status.HTTP_200_OK
            ad = response.json()["ads"][0]
            created_ids.append(ad["id"])
            assert ad["filename"].endswith(expected_ext)
            assert (tmp_path / ad["filename"]).read_bytes() == payload
        finally:
            for ad_id in created_ids:
                row = db_session.get(WinningAd, ad_id)
                if row:
                    db_session.delete(row)
            db_session.commit()

    def test_template_upload_requires_auth_and_permission(
        self, client, template_viewer_headers, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(templates_module, "UPLOAD_DIR", tmp_path)

        unauth = client.post(
            "/api/v1/templates/upload",
            files=[("images", ("sample.png", BytesIO(VALID_PNG), "image/png"))],
        )
        assert unauth.status_code == status.HTTP_401_UNAUTHORIZED

        forbidden = client.post(
            "/api/v1/templates/upload",
            files=[("images", ("sample.png", BytesIO(VALID_PNG), "image/png"))],
            headers=template_viewer_headers,
        )
        assert forbidden.status_code == status.HTTP_403_FORBIDDEN
        assert list(tmp_path.iterdir()) == []

    def test_uploads_static_responses_include_sandbox_csp_and_nosniff(self, client):
        filename = f"test_csp_{uuid.uuid4().hex}.png"
        target = uploads_module.UPLOAD_DIR / filename
        target.write_bytes(VALID_PNG)
        try:
            response = client.get(f"/uploads/{filename}")
            assert response.status_code == status.HTTP_200_OK
            assert response.headers.get("X-Content-Type-Options") == "nosniff"
            csp = response.headers.get("Content-Security-Policy", "")
            assert "sandbox" in csp
            assert "script-src 'none'" in csp
            assert "object-src 'none'" in csp
            assert "frame-ancestors 'none'" in csp
            assert "script-src 'self'" not in csp
        finally:
            target.unlink(missing_ok=True)
