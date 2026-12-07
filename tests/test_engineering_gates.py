"""Phase 0 tests for monorepo engineering gates, slice/table isolation, and worker separation."""

from __future__ import annotations

import ast
import json
from pathlib import Path
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]


class Phase0EngineeringGatesTest(unittest.TestCase):
    def test_file_size_ratchet_catches_new_growth_and_unratcheted_shrink(self):
        from scripts.gates import check_file_size

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "backend/app").mkdir(parents=True)
            (root / "frontend/src").mkdir(parents=True)
            baseline = root / "baseline.json"
            baseline.write_text(json.dumps({"backend/app/big.py": {"max": 1050, "plan": "docs/plans/test.md"}}))

            # 1. Exact baseline passes
            (root / "backend/app/big.py").write_text("x = 1\n" * 1050)
            (root / "backend/app/small.py").write_text("x = 1\n" * 200)
            self.assertEqual(check_file_size.evaluate(root, baseline), [])

            # 2. Unlisted file > 1000 fails
            (root / "frontend/src/Page.tsx").write_text("export const a = 1;\n" * 1001)
            errors = check_file_size.evaluate(root, baseline)
            self.assertTrue(any("frontend/src/Page.tsx" in e and "new oversized file" in e for e in errors), errors)
            (root / "frontend/src/Page.tsx").unlink()

            # 3. Baseline file growing past max fails
            (root / "backend/app/big.py").write_text("x = 1\n" * 1055)
            errors = check_file_size.evaluate(root, baseline)
            self.assertTrue(any("exceeds allowed max 1050" in e for e in errors), errors)

            # 4. Baseline file shrinking below max fails until ratcheted down
            (root / "backend/app/big.py").write_text("x = 1\n" * 1020)
            errors = check_file_size.evaluate(root, baseline)
            self.assertTrue(any("lower max" in e for e in errors), errors)

            # 5. --write lowers max and removes entries <= 1000 without ever raising
            check_file_size.ratchet_down(root, baseline)
            self.assertEqual(json.loads(baseline.read_text())["backend/app/big.py"]["max"], 1020)
            self.assertEqual(check_file_size.evaluate(root, baseline), [])

            (root / "backend/app/big.py").write_text("x = 1\n" * 900)
            check_file_size.ratchet_down(root, baseline)
            self.assertEqual(json.loads(baseline.read_text()), {})
            self.assertEqual(check_file_size.evaluate(root, baseline), [])

    def test_boundary_gate_seals_packages_slices_client_entries_and_ui_layers(self):
        from scripts.gates import check_boundaries

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel in [
                "packages/py/adstudio_money/adstudio_money",
                "packages/ts/contracts/src",
                "frontend/packages/contracts/src",
                "frontend/packages/ui/src",
                "backend/app/slices/catalog",
                "backend/app/slices/delivery",
                "backend/app/services",
                "backend/app/api/v1",
                "frontend/src/features/catalog",
                "frontend/src/pages",
                "frontend/src/lib",
            ]:
                (root / rel).mkdir(parents=True)

            baseline = root / "logic-ui.json"
            baseline.write_text("[]")

            # Valid imports pass
            (root / "packages/py/adstudio_money/adstudio_money/__init__.py").write_text("from decimal import Decimal\n")
            (root / "packages/ts/contracts/src/index.ts").write_text("export interface ApiError { code: string }\n")
            (root / "frontend/packages/contracts/src/index.ts").write_text("export interface ApiErrorDetail { code: string }\n")
            (root / "frontend/packages/ui/src/StatusBadge.tsx").write_text("export const StatusBadge = () => null;\n")
            (root / "frontend/packages/ui/src/index.ts").write_text(
                "import type { ApiErrorDetail } from '@adstudio/contracts';\nexport { StatusBadge } from './StatusBadge';\nexport type { ApiErrorDetail };\n"
            )
            (root / "backend/app/slices/catalog/__init__.py").write_text("from .service import get_brand\n__all__ = ['get_brand']\n")
            (root / "backend/app/slices/catalog/service.py").write_text("def get_brand(brand_id: str):\n    return brand_id\n")
            (root / "backend/app/slices/delivery/service.py").write_text("from app.slices.catalog import get_brand\n")
            (root / "frontend/src/features/catalog/index.ts").write_text("export const catalogApi = {};\n")
            (root / "frontend/src/features/catalog/client.ts").write_text("export const CatalogBadge = () => null;\n")
            (root / "frontend/src/pages/BrandsPage.tsx").write_text(
                "import { catalogApi } from '../features/catalog';\nimport { CatalogBadge } from '../features/catalog/client';\n"
            )
            self.assertEqual(check_boundaries.evaluate(root, baseline), [])

            # Violation A: package importing app code (including frontend/packages -> frontend/src)
            (root / "packages/py/adstudio_money/adstudio_money/bad.py").write_text("from app.models import Brand\n")
            (root / "packages/ts/contracts/src/bad.ts").write_text("import { x } from '../../../frontend/src/pages/BrandsPage';\n")
            (root / "frontend/packages/ui/src/bad_alias.ts").write_text("import { x } from '@/pages/BrandsPage';\n")
            (root / "frontend/packages/ui/src/bad_rel.ts").write_text("import { x } from '../../src/pages/BrandsPage';\n")
            (root / "frontend/packages/ui/src/bad_rel_deep.ts").write_text("import { x } from '../../../src/pages/BrandsPage';\n")
            # Violation B: outside slice reaching slice internals
            (root / "backend/app/slices/delivery/bad.py").write_text("from app.slices.catalog.models import Brand\n")
            (root / "frontend/src/pages/BadPage.tsx").write_text("import { secret } from '../features/catalog/internal';\n")
            # Violation C: client.ts reaching node/server-only modules
            (root / "frontend/src/features/catalog/client.ts").write_text("import crypto from 'node:crypto';\n")
            # Violation D: service/lib importing UI/API layer
            (root / "backend/app/services/bad_service.py").write_text("from app.api.v1 import brands\n")
            (root / "frontend/src/lib/badLib.ts").write_text("import BrandsPage from '../pages/BrandsPage';\n")

            errors = check_boundaries.evaluate(root, baseline)
            self.assertGreaterEqual(len(errors), 10, errors)
            joined = "\n".join(errors)
            self.assertIn("package may not import app code", joined)
            self.assertIn("frontend/packages/ui/src/bad_alias.ts: package may not import app code (@/pages/BrandsPage)", joined)
            self.assertIn("frontend/packages/ui/src/bad_rel.ts: package may not import app code (../../src/pages/BrandsPage)", joined)
            self.assertIn("frontend/packages/ui/src/bad_rel_deep.ts: package may not import app code (../../../src/pages/BrandsPage)", joined)
            self.assertIn("slice internal import", joined)
            self.assertIn("client entry may not import server-only module", joined)
            self.assertIn("logic layer may not import UI/route layer", joined)

    def test_table_isolation_and_workspace_scoping_gates(self):
        from scripts.gates import check_table_isolation
        from sqlalchemy import Column, MetaData, String, Table, select
        from app.slices.workspace_scope import require_workspace_id, with_workspace

        # Runtime workspace_scope helper invariants
        with self.assertRaises(ValueError):
            require_workspace_id(None)
        with self.assertRaises(ValueError):
            require_workspace_id("   ")
        self.assertEqual(require_workspace_id("test-ws-123"), "test-ws-123")

        meta = MetaData()
        sample = Table(
            "test_brands",
            meta,
            Column("id", String, primary_key=True),
            Column("workspace_id", String, nullable=False),
        )
        with self.assertRaises(ValueError):
            with_workspace(select(sample), "", sample)
        scoped_sql = str(with_workspace(select(sample), "test-ws-1", sample).compile())
        self.assertIn("test_brands.workspace_id", scoped_sql)

        # Static AST gate on synthetic tree
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "backend/app/slices/catalog").mkdir(parents=True)
            (root / "backend/app/slices/delivery").mkdir(parents=True)

            ownership = root / "ownership.json"
            ownership.write_text(
                json.dumps(
                    {
                        "root_identity_tables": ["users", "workspaces"],
                        "global_tables": ["users", "workspaces"],
                        "slices": {
                            "platform": ["users", "workspaces"],
                            "catalog": ["brands"],
                            "delivery": ["delivery_jobs"],
                        },
                    }
                )
            )
            fk_baseline = root / "fk-baseline.json"
            fk_baseline.write_text("[]")
            rls_pending = root / "rls-pending.json"
            rls_pending.write_text('["delivery_jobs"]')

            (root / "backend/app/slices/platform").mkdir(parents=True)
            (root / "backend/app/slices/platform/models.py").write_text(
                "class User:\n    __tablename__ = 'users'\nclass Workspace:\n    __tablename__ = 'workspaces'\n"
            )
            (root / "backend/app/slices/catalog/models.py").write_text(
                "class Brand:\n    __tablename__ = 'brands'\n    workspace_id = Column(String, ForeignKey('workspaces.id'))\n"
            )
            # Valid scoped query passes when RLS is registered on slice table
            (root / "backend/app/slices/catalog/service.py").write_text(
                "from app.slices.workspace_scope import with_workspace\n"
                "from .models import Brand\n"
                "def list_brands(db, ws_id):\n"
                "    return db.scalars(with_workspace(select(Brand), ws_id, Brand)).all()\n"
            )
            # Cross-slice FK + unscoped query + unowned table + missing slice RLS all fail
            (root / "backend/app/slices/delivery/models.py").write_text(
                "class DeliveryJob:\n    __tablename__ = 'delivery_jobs'\n    brand_id = Column(String, ForeignKey('brands.id'))\n"
                "class Mystery:\n    __tablename__ = 'mystery_table'\n"
            )
            (root / "backend/app/slices/catalog/bad_service.py").write_text(
                "from .models import Brand\n"
                "def leak_all(db):\n"
                "    return db.query(Brand).all()\n"
            )
            errors = check_table_isolation.evaluate(
                root,
                ownership,
                fk_baseline,
                rls_pending_path=rls_pending,
                rls_enforced_tables=set(),
            )
            joined = "\n".join(errors)
            self.assertIn("cross-slice ForeignKey", joined)
            self.assertIn("mystery_table", joined)
            self.assertIn("unscoped query on workspace table", joined)
            self.assertIn("missing PostgreSQL RLS", joined)

    def test_test_integrity_and_pure_move_guards(self):
        from scripts.gates import check_test_integrity, verify_pure_move

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "backend/tests").mkdir(parents=True)
            (root / "backend/orphan").mkdir(parents=True)
            (root / "frontend/src").mkdir(parents=True)
            skip_baseline = root / "skips.json"
            skip_baseline.write_text("[]")

            (root / "backend/tests/test_ok.py").write_text(
                "import pytest\n# skip-reason: #42\n@pytest.mark.skip('tracked')\ndef test_tracked():\n    pass\n"
            )
            (root / "frontend/src/Widget.test.tsx").write_text("it.only('focuses', () => {});\nit.skip('untracked', () => {});\n")
            (root / "backend/orphan/test_hidden.py").write_text("def test_hidden():\n    assert True\n")

            errors = check_test_integrity.evaluate(root, skip_baseline)
            joined = "\n".join(errors)
            self.assertIn(".only", joined)
            self.assertIn("skip-reason", joined)
            self.assertIn("orphaned test file", joined)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "base"
            head = Path(tmp) / "head"
            (base / "backend/app/services").mkdir(parents=True)
            (head / "backend/app/services").mkdir(parents=True)
            (head / "backend/app/slices/catalog").mkdir(parents=True)
            (head / ".moves").mkdir(parents=True)

            (base / "backend/app/services/brand_logic.py").write_text(
                "from app.core.config import settings\n\ndef normalize_brand(name: str) -> str:\n    return name.strip()\n"
            )
            (head / "backend/app/slices/catalog/service.py").write_text(
                "from app.core.config import settings\n\ndef normalize_brand(name: str) -> str:\n    return name.strip()\n"
            )
            (head / "backend/app/services/brand_logic.py").write_text(
                "# @moved-to backend/app/slices/catalog/service.py\nfrom app.slices.catalog import *\n"
            )
            move_spec = {
                "moves": [
                    {
                        "from": "backend/app/services/brand_logic.py",
                        "to": "backend/app/slices/catalog/service.py",
                        "import_rewrites": {},
                    }
                ]
            }
            (head / ".moves/2026-12-06-catalog.json").write_text(json.dumps(move_spec))
            self.assertEqual(verify_pure_move.evaluate_trees(base, head), [])

            # Mutating logic inside a pure move fails
            (head / "backend/app/slices/catalog/service.py").write_text(
                "from app.core.config import settings\n\ndef normalize_brand(name: str) -> str:\n    return name.lower()\n"
            )
            move_errors = verify_pure_move.evaluate_trees(base, head)
            self.assertTrue(any("differs beyond mapped imports" in e for e in move_errors), move_errors)

    def test_changelog_gate_freezes_archive_and_validates_fragments(self):
        from scripts.gates import check_changelog

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "changelog.d").mkdir()
            (root / "docs/plans").mkdir(parents=True)
            (root / "docs/plans/sample.md").write_text("# Plan\n")
            archive = root / "CHANGELOG.md"
            archive.write_text("# Frozen Changelog\n")
            digest_file = root / "changelog.sha256"
            digest_file.write_text(check_changelog.sha256_file(archive) + "\n")

            frag = root / "changelog.d/2026-12-06-sample.md"
            frag.write_text(
                "## [2026-12-06]\n\n### Added\n- Enforced slice boundaries.\n\nPlan: docs/plans/sample.md\nTests: 12 passing, 0 failing\n"
            )
            self.assertEqual(check_changelog.evaluate(root, digest_file), [])

            # Editing CHANGELOG.md fails
            archive.write_text("# Frozen Changelog\nextra conflict line\n")
            self.assertTrue(any("CHANGELOG.md is frozen" in e for e in check_changelog.evaluate(root, digest_file)))

    def test_web_app_does_not_start_background_workers_and_sync_worker_owns_them(self):
        main_src = (REPO_ROOT / "backend/app/main.py").read_text()
        self.assertNotIn("workers.start", main_src)
        self.assertNotIn("workers.stop", main_src)

        worker_src = (REPO_ROOT / "backend/app/sync_worker.py").read_text()
        self.assertIn("workers.start", worker_src)
        self.assertIn("workers.stop", worker_src)

        tree = ast.parse(main_src)
        imported_modules = [
            node.module
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module
        ]
        self.assertNotIn("app.delivery.runtime", imported_modules)

    def test_docker_and_compose_keep_python_packages_outside_backend_bind_mount(self):
        compose_src = (REPO_ROOT / "docker-compose.yml").read_text()
        backend_docker = (REPO_ROOT / "backend/Dockerfile").read_text()
        worker_docker = (REPO_ROOT / "backend/Dockerfile.sync-worker").read_text()
        sitecustomize_src = (REPO_ROOT / "backend/sitecustomize.py").read_text()

        self.assertIn("COPY packages/py/ /opt/adstudio/py/", backend_docker)
        self.assertIn("/opt/adstudio/py", backend_docker)
        self.assertNotIn("COPY packages/py/ /app/packages/py/", backend_docker)

        self.assertIn("COPY packages/py/ /opt/adstudio/py/", worker_docker)
        self.assertIn("/opt/adstudio/py", worker_docker)
        self.assertNotIn("COPY packages/py/ /app/packages/py/", worker_docker)

        self.assertEqual(compose_src.count("./packages/py:/opt/adstudio/py:ro"), 2)
        self.assertIn("/opt/adstudio/py", sitecustomize_src)

        ci_src = (REPO_ROOT / ".github/workflows/test.yml").read_text()
        self.assertIn("app/slices/", ci_src)
        self.assertIn("../packages/py/", ci_src)
        self.assertIn("npm run typecheck", ci_src)

    def test_live_repository_passes_all_engineering_gates(self):
        from scripts.gates import run_all

        report = run_all.run_checks(REPO_ROOT)
        self.assertEqual(report["failures"], [], json.dumps(report, indent=2))


if __name__ == "__main__":
    unittest.main()
