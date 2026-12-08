from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from alembic import command
from app.config import get_settings


def _replace_db_name(url: str, new_db: str) -> str:
    base, _, _old_db = url.rpartition("/")
    return f"{base}/{new_db}"


def test_alembic_migration_creates_all_tables_constraints_and_indexes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run Alembic upgrade head against a fresh database and inspect schema objects."""
    base_url = get_settings().DATABASE_URL
    fresh_db = "flagship_migration_test"
    admin_url = _replace_db_name(base_url, "postgres")
    fresh_url = _replace_db_name(base_url, fresh_db)

    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{fresh_db}"'))
        conn.execute(text(f'CREATE DATABASE "{fresh_db}"'))

    try:
        monkeypatch.setenv("DATABASE_URL", fresh_url)
        get_settings.cache_clear()

        backend_dir = Path(__file__).resolve().parents[2]
        alembic_cfg = Config(str(backend_dir / "alembic.ini"))
        alembic_cfg.set_main_option("script_location", str(backend_dir / "alembic"))
        command.upgrade(alembic_cfg, "head")

        fresh_engine = create_engine(fresh_url)
        inspector = inspect(fresh_engine)

        expected_tables = {
            "users",
            "projects",
            "environments",
            "flags",
            "flag_settings",
            "experiments",
            "events",
            "audit_log",
        }
        assert expected_tables.issubset(set(inspector.get_table_names()))

        env_uniques = {
            tuple(sorted(uc["column_names"]))
            for uc in inspector.get_unique_constraints("environments")
        }
        assert ("name", "project_id") in env_uniques
        assert ("api_key_hash",) in env_uniques

        flag_uniques = {
            tuple(sorted(uc["column_names"])) for uc in inspector.get_unique_constraints("flags")
        }
        assert ("key", "project_id") in flag_uniques

        setting_uniques = {
            tuple(sorted(uc["column_names"]))
            for uc in inspector.get_unique_constraints("flag_settings")
        }
        assert ("environment_id", "flag_id") in setting_uniques

        with fresh_engine.connect() as conn:
            rows = conn.execute(
                text("SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'")
            ).fetchall()
        indexes = {name: definition for name, definition in rows}

        assert "ix_users_email_lower" in indexes
        assert "UNIQUE INDEX" in indexes["ix_users_email_lower"]
        assert "lower(email)" in indexes["ix_users_email_lower"]

        assert "ix_projects_owner_id" in indexes
        assert "ix_experiments_one_running" in indexes
        assert "WHERE (status = 'running'::text)" in indexes["ix_experiments_one_running"]
        assert "ix_events_env_event_created" in indexes
        assert "ix_events_exp_user" in indexes
        assert "ix_events_unique_exposure" in indexes
        assert "WHERE (event_name = 'exposure'::text)" in indexes["ix_events_unique_exposure"]
        assert "ix_audit_log_flag_created_desc" in indexes
        assert "DESC" in indexes["ix_audit_log_flag_created_desc"]

        fresh_engine.dispose()
    finally:
        with admin_engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{fresh_db}"'))
        admin_engine.dispose()
        get_settings.cache_clear()
