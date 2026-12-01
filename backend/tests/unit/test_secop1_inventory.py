"""Inventario SECOP I del proveedor: contrato de tabla, identidad y rechazo explícito; sin red."""

from unittest.mock import Mock

import pytest

from public_procurement.licitaciones_cdp import secop1_inventory as inventory
from public_procurement.shared import secop1

CONSTANCIA = "26-13-12345678"
HEADERS = ["Nombre", "Tipo", "Tamaño", "Fecha publicación del documento", "Documento"]


def path(n, constancia=CONSTANCIA, extension="pdf"):
    return f"/2020/2020Q2/2026/INVMC/1/{constancia}/INVMC_PROCESO_{constancia}_1_{n}.{extension}"


def row(name, relative_path, size="5.39 MB", extension="pdf"):
    return [
        name,
        f"<img src='/img/extensiones/{extension}.svg' class='table_icono_tipo' />",
        f"<span class='text-nowrap'>{size}</span>",
        "26-11-2026 <br> 06:27 pm",
        f"<a onclick='window.openDocumentoSecop1(\"{relative_path}\")'>"
        "<i class='icon-Descargas-click'></i> Descargar</a>",
    ]


def body(rows, count=None):
    return {
        "status": 1,
        "cantidad": len(rows) if count is None else count,
        "documentos": {"encabezados": HEADERS, "campos": rows},
    }


# Fila real, literal, de Licitaciones.info (MC-MC-055-2026, Coromoro; observada 2026-12-01).
REAL_CONSTANCIA = "26-13-14855102"
REAL_PATH = (
    "/2020/2020Q2/2026/INVMC/268217011/26-13-14855102/"
    "INVMC_PROCESO_26-13-14855102_268217011_141008811.pdf"
)
REAL_ROW = [
    "Invitación",
    "<img src='/img/extensiones/pdf.svg' class='table_icono_tipo' />",
    "<span class='text-nowrap'>7.95 MB</span>",
    "30-11-2026 <br> 06:19 pm",
    "<a onclick='window.openDocumentoSecop1(\"" + REAL_PATH + "\")'>"
    "<i class='icon-Descargas-click'></i> Descargar</a>",
]


def test_real_provider_row_is_parsed_into_identity_and_acquisition_reference():
    # Arrange
    payload = {
        "status": 1,
        "cantidad": 1,
        "documentos": {"encabezados": HEADERS, "campos": [REAL_ROW]},
    }
    # Act
    parsed = inventory.parse_page(payload, REAL_CONSTANCIA)
    # Assert
    assert parsed.issues == []
    (document,) = parsed.documents
    assert document.original_name == "Invitación"
    assert document.extension == "pdf"
    assert document.displayed_size == "7.95 MB"
    assert document.displayed_size_bytes == round(7.95 * 1024**2)
    assert document.relative_path == REAL_PATH
    assert document.document_id == secop1.document_identity(REAL_CONSTANCIA, REAL_PATH)


def test_parse_page_builds_verifiable_references_without_urls():
    # Arrange
    rows = [row("Invitación", path(1)), row("ESTUDIOS PREVIOS", path(2), "675 KB")]
    # Act
    parsed = inventory.parse_page(body(rows), CONSTANCIA)
    # Assert
    assert parsed.issues == []
    assert parsed.declared_count == 2
    first = parsed.documents[0]
    assert first.document_id == secop1.document_identity(CONSTANCIA, path(1))
    assert first.relative_path == path(1)
    assert first.original_name == "Invitación"
    assert first.extension == "pdf"
    assert first.displayed_size_bytes == round(5.39 * 1024**2)
    assert parsed.documents[1].displayed_size_bytes == 675 * 1024
    assert not hasattr(first, "source_url")


@pytest.mark.parametrize(
    ("bad", "code"),
    [
        (row("Otro proceso", path(3, "26-13-99999999")), "constancia_mismatch"),
        (row("Formato", path(4, extension="docx")), "format_mismatch"),
        (
            [*row("Sin control", path(5))[:4], "<a href='https://x'>x</a>"],
            "ambiguous_document_control",
        ),
        (["solo", "tres", "celdas"], "invalid_row"),
    ],
)
def test_invalid_rows_are_explicit_issues_not_silent_documents(bad, code):
    parsed = inventory.parse_page(body([row("Invitación", path(1)), bad]), CONSTANCIA)
    assert [d.relative_path for d in parsed.documents] == [path(1)]
    assert parsed.issues == [{"row": 2, "code": code}]


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {"status": 0},
        {"status": 1, "documentos": {"encabezados": ["Item", "Nombre", "Tipo", "Documento"]}},
        {"status": 1, "documentos": {"encabezados": HEADERS, "campos": "x"}},
    ],
)
def test_unknown_contract_is_an_error_never_an_empty_inventory(payload):
    with pytest.raises(inventory.Secop1InventoryError):
        inventory.parse_page(payload, CONSTANCIA)


def test_secop2_table_contract_is_rejected_by_secop1_parser():
    secop2 = {
        "status": 1,
        "documentos": {"encabezados": ["Item", "Nombre", "Tipo", "Documento"], "campos": []},
    }
    with pytest.raises(inventory.Secop1InventoryError, match="desconocido"):
        inventory.parse_page(secop2, CONSTANCIA)


def test_fetch_inventory_sends_explicit_null_phase_and_stops_at_declared_count():
    # Arrange
    post = Mock(
        side_effect=[
            body([row("Invitación", path(1))], count=2),
            body([row("Anexo técnico", path(2))], count=2),
        ]
    )
    # Act
    result = inventory.fetch_inventory(
        post, id_contrato=77, id_fuente_contract=2, constancia=CONSTANCIA
    )
    # Assert
    assert [d.relative_path for d in result.documents] == [path(1), path(2)]
    assert post.call_count == 2
    endpoint, payload = post.call_args_list[0].args
    assert endpoint == "/cliente/contratos/obtener-documentos-proceso"
    assert payload == {"idContrato": 77, "id_fuente_contract": 2, "idUltimaFase": None, "page": 1}


def test_fetch_inventory_empty_page_ends_inventory():
    post = Mock(
        side_effect=[body([row("Invitación", path(1))], count=9), {"status": 1, "documentos": []}]
    )
    result = inventory.fetch_inventory(
        post, id_contrato=1, id_fuente_contract=2, constancia=CONSTANCIA
    )
    assert len(result.documents) == 1
    assert post.call_count == 2


def test_repeated_page_is_incomplete_inventory():
    page = body([row("Invitación", path(1))], count=9)
    with pytest.raises(inventory.Secop1InventoryError, match="repetida"):
        inventory.fetch_inventory(
            Mock(return_value=page), id_contrato=1, id_fuente_contract=2, constancia=CONSTANCIA
        )


def test_invalid_constancia_never_requests_the_provider():
    post = Mock()
    with pytest.raises(inventory.Secop1InventoryError):
        inventory.fetch_inventory(post, id_contrato=1, id_fuente_contract=2, constancia="ABC")
    post.assert_not_called()
