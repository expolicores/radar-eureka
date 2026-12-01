"""Identidad SECOP I única alrededor de la constancia; sin red."""

import hashlib

import pytest

from public_procurement.shared import secop1

CONSTANCIA = "26-13-14824613"
PATH = f"/2020/2020Q2/2026/INVMC/215522011/{CONSTANCIA}/INVMC_PROCESO_{CONSTANCIA}_1_2.pdf"


@pytest.mark.parametrize("value", ["26-13-14824613", "26-1-1", "99-999-12345678901234"])
def test_valid_constancia_accepts_observed_shape(value):
    assert secop1.valid_constancia(value) == value


@pytest.mark.parametrize(
    "value",
    ["", "2026-13-1", "26-1300-1", "26-13-", "26_13_1", "26-13-1 ", "ABC", None, 261314824613],
)
def test_valid_constancia_rejects_everything_else(value):
    assert secop1.valid_constancia(value) is None


def test_process_identity_round_trip():
    identity = secop1.process_identity(CONSTANCIA)
    assert identity == "secop1:26-13-14824613"
    assert secop1.constancia_from_identity(identity) == CONSTANCIA
    assert secop1.constancia_from_identity("licitaciones_info:730001:77") is None
    with pytest.raises(ValueError, match="Constancia"):
        secop1.process_identity("26-13-x")


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            f"https://www.contratos.gov.co/consultas/detalleProceso.do?numConstancia={CONSTANCIA}",
            CONSTANCIA,
        ),
        (f"https://contratos.gov.co/x?numConstancia={CONSTANCIA}", CONSTANCIA),
        (f"https://evil.example/x?numConstancia={CONSTANCIA}", None),
        ("https://www.contratos.gov.co/x?numConstancia=ABC-1", None),
        (f"https://www.contratos.gov.co/x?numConstancia={CONSTANCIA}&numConstancia=26-1-1", None),
        ("http://[invalid", None),
        (None, None),
    ],
)
def test_constancia_from_url_only_trusts_official_host_and_exact_value(url, expected):
    assert secop1.constancia_from_url(url) == expected


def test_document_identity_is_constancia_plus_hash_of_published_path():
    identity = secop1.document_identity(CONSTANCIA, PATH)
    assert identity == f"secop1:{CONSTANCIA}:{hashlib.sha256(PATH.encode()).hexdigest()}"
    assert len(identity) <= 128
    assert secop1.document_matches_reference(identity, PATH)
    assert not secop1.document_matches_reference(identity, PATH.replace("_2.pdf", "_3.pdf"))


@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("relative/no/slash.pdf", "invalid_relative_path"),
        ("/a/../b.pdf", "invalid_relative_path"),
        ("https://www.contratos.gov.co/a/b.pdf", "invalid_relative_path"),
        (f"/x/26-13-1/INVMC_PROCESO_{CONSTANCIA}_1.pdf", "constancia_mismatch"),
        (f"/x/{CONSTANCIA}/INVMC_PROCESO_26-13-1_1.pdf", "constancia_mismatch"),
        ("/x/y/sin_constancia.pdf", "constancia_mismatch"),
    ],
)
def test_relative_path_must_belong_exactly_to_the_constancia(path, code):
    with pytest.raises(ValueError, match=code):
        secop1.document_identity(CONSTANCIA, path)
