# tests/test_g2_strada_3.py — lo stesso file caricato due volte non raddoppia il conto
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from src.main import app
from src.services.import_registry import RegistroImport, get_registro

client = TestClient(app, raise_server_exceptions=False)

RIGHE = ["date,description,amount,currency"] + [
    f"2026-09-01,Movimento {i},{'-1' if i % 29 == 0 else '10.00'},EUR" for i in range(200)
]
ESTRATTO = ("\n".join(RIGHE) + "\n").encode()  # 200 righe, 7 sbagliate: 193 buone


@pytest.fixture
def registro() -> Iterator[RegistroImport]:
    nuovo = RegistroImport()
    app.dependency_overrides[get_registro] = lambda: nuovo
    yield nuovo
    app.dependency_overrides.pop(get_registro, None)


def carica(contenuto: bytes, nome: str = "estratto.csv", chiave: str | None = None):
    headers = {"Idempotency-Key": chiave} if chiave else {}
    return client.post(
        "/api/ai/movements/import",
        files={"file": (nome, contenuto, "text/csv")},
        headers=headers,
    )


def test_lo_stesso_file_caricato_di_nuovo_non_raddoppia_il_conto(registro):
    prima = carica(ESTRATTO, chiave="ops-2026-12-22")
    di_nuovo = carica(ESTRATTO, chiave="ops-2026-12-22")  # un nuovo tentativo, stessa chiave
    rinominato = carica(ESTRATTO, nome="estratto (1).csv")  # stesso contenuto, senza chiave
    assert prima.status_code == di_nuovo.status_code == rinominato.status_code == 200
    assert prima.json() == di_nuovo.json() == rinominato.json()  # lo stesso esito, stesso corpo
    assert "Idempotent-Replayed" not in prima.headers
    assert di_nuovo.headers["Idempotent-Replayed"] == "true"
    assert rinominato.headers["Idempotent-Replayed"] == "true"
    assert registro.righe_importate == 193  # non 386, non 579

    # la stessa chiave con un file diverso: un conflitto, nella busta, e il conto non si muove
    conflitto = carica(ESTRATTO + b"2026-09-02,Coop,5.00,EUR\n", chiave="ops-2026-12-22")
    assert conflitto.status_code == 409 and conflitto.json()["error"] == "IDEMPOTENCY_CONFLICT"
    assert registro.righe_importate == 193
