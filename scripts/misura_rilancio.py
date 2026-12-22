# scripts/misura_rilancio.py — quante righe entrano caricando più volte lo stesso estratto
# Gira su main (prima della strada) e sul ramo (dopo): stesso comando, si confrontano i numeri.
#   uv run python scripts/misura_rilancio.py
# Conta come «entrate» le righe delle risposte senza Idempotent-Replayed: è quello che sommerebbe
# un chiamante che si fida dell'imported_count.
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# gli stessi valori minimi di conftest.py: lo script deve girare anche senza .env
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost:5432/test")
os.environ.setdefault("JWT_SECRET", "segreto-dei-test-lungo-almeno-trentadue-caratteri")

from fastapi.testclient import TestClient  # noqa: E402

from src.main import app  # noqa: E402

RIGHE = ["date,description,amount,currency"] + [
    f"2026-10-01,Misura {i},{'-1' if i % 29 == 0 else '10.00'},EUR" for i in range(200)
]
ESTRATTO = ("\n".join(RIGHE) + "\n").encode()  # 193 buone, 7 sbagliate
client = TestClient(app, raise_server_exceptions=False)


def carica(nome: str, contenuto: bytes = ESTRATTO, chiave: str | None = None) -> tuple[int, int]:
    """(status, righe entrate secondo la risposta)."""
    headers = {"Idempotency-Key": chiave} if chiave else {}
    r = client.post(
        "/api/ai/movements/import", files={"file": (nome, contenuto, "text/csv")}, headers=headers
    )
    if r.status_code != 200 or r.headers.get("Idempotent-Replayed") == "true":
        return r.status_code, 0
    return r.status_code, int(r.json()["imported_count"])


def main() -> None:
    casi = [
        ("stesso file, stessa chiave", "estratto.csv", ESTRATTO, "misura-0001"),
        ("stesso file, senza chiave", "estratto.csv", ESTRATTO, None),
        ("stesso file rinominato", "estratto (1).csv", ESTRATTO, None),
    ]
    totale = 0
    print("caricamento                         status  righe entrate")
    for i, (nome_caso, nome, contenuto, chiave) in enumerate(casi, start=1):
        status, entrate = carica(nome, contenuto, chiave)
        totale += entrate
        print(f"  {i}. {nome_caso:<31} {status}     {entrate}")
    altro = ESTRATTO + b"2026-10-02,Coop,5.00,EUR\n"
    status, entrate = carica("estratto.csv", altro, "misura-0001")
    print(f"  4. {'stessa chiave, file diverso':<31} {status}     {entrate}")
    print(f"Righe entrate con tre caricamenti dello stesso estratto: {totale} (quelle vere: 193)")
    esito = "rifiutato (409)" if status == 409 else "ACCETTATO"
    print(f"Stessa chiave con un file diverso: {esito}")


if __name__ == "__main__":
    main()
