import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text

from public_procurement.documents.repositories import (
    AcquisitionAttemptRecord,
    DocumentProcessRecord,
    DocumentRecord,
    DocumentVersionRecord,
)


def _load(name: str):  # type: ignore[no-untyped-def]
    path = Path(__file__).resolve().parents[3] / "alembic/versions" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migration_matches_models_in_disposable_memory(monkeypatch) -> None:
    migration = _load("0007_documents_schema")
    reference = _load("0021_document_acq_reference")
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            connection.execute(text("ATTACH DATABASE ':memory:' AS documents"))
            # SQLite usa ATTACH como esquema; omitir solo CREATE/DROP SCHEMA de PostgreSQL.
            monkeypatch.setattr(migration.op, "execute", lambda sql: None)
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
                reference.upgrade()
                for model in (
                    DocumentRecord,
                    DocumentProcessRecord,
                    DocumentVersionRecord,
                    AcquisitionAttemptRecord,
                ):
                    columns = inspect(connection).get_columns(
                        model.__tablename__, schema="documents"
                    )
                    assert {c["name"]: c["nullable"] for c in columns} == {
                        c.name: c.nullable for c in model.__table__.columns
                    }
                unique = inspect(connection).get_unique_constraints(
                    "document_version", schema="documents"
                )
                assert any(c["column_names"] == ["document_id", "sha256"] for c in unique)
                reference.downgrade()
                migration.downgrade()
            assert inspect(connection).get_table_names(schema="documents") == []
    finally:
        engine.dispose()


def test_reference_downgrade_refuses_to_drop_secop1_documents(monkeypatch) -> None:
    import pytest

    migration = _load("0007_documents_schema")
    reference = _load("0021_document_acq_reference")
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            connection.execute(text("ATTACH DATABASE ':memory:' AS documents"))
            monkeypatch.setattr(migration.op, "execute", lambda sql: None)
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
                reference.upgrade()
                connection.execute(
                    text(
                        "INSERT INTO documents.document (id, dataset_id, id_documento, "
                        "portfolio_id, original_name, status, created_at, queried_at, "
                        "acquisition_reference) VALUES ('1', 'secop1-licinfo', 'd', 'p', 'n', "
                        "'pending', '2026-11-27', '2026-11-27', '/x/y.pdf')"
                    )
                )
                with pytest.raises(RuntimeError, match="SECOP I"):
                    reference.downgrade()
    finally:
        engine.dispose()
