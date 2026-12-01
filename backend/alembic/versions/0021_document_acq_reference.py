"""Referencia de adquisición propia de la fuente (SECOP I: ruta relativa publicada).

Columna aditiva y nula: los documentos SECOP II existentes no cambian.
"""

import sqlalchemy as sa
from alembic import context, op

revision = "0021_document_acq_reference"
down_revision = "0020_review_temporal_trace"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "document",
        sa.Column("acquisition_reference", sa.Text(), nullable=True),
        schema="documents",
    )


def _full_teardown() -> bool:
    """Bajada a base: 0007 elimina el esquema documents completo, sin estado parcial."""
    try:
        return context.get_revision_argument() is None
    except (AttributeError, NameError, KeyError):
        # Fuera de un entorno Alembic (p. ej. Operations directo) se asume bajada parcial.
        return False


def downgrade():
    # Una bajada parcial deja vivo documents con filas que el código anterior no puede leer:
    # nunca se borran ni se ocultan en silencio.
    if not _full_teardown():
        remaining = (
            op.get_bind()
            .execute(
                sa.text(
                    "SELECT count(*) FROM documents.document "
                    "WHERE acquisition_reference IS NOT NULL OR dataset_id <> 'dmgg-8hin'"
                )
            )
            .scalar_one()
        )
        if remaining:
            raise RuntimeError(
                "Existen documentos SECOP I registrados; elimínelos explícitamente antes de "
                "revertir parcialmente."
            )
    op.drop_column("document", "acquisition_reference", schema="documents")
