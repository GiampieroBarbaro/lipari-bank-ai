# scripts/misura_produzione.py — quanti valori di sviluppo respinge una configurazione di produzione
# Gira su main (prima della strada) e sul ramo (dopo): stesso comando, si confrontano i numeri.
#   uv run python scripts/misura_produzione.py
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# gli stessi valori minimi di conftest.py, scritti qui perché su main src.sviluppo non esiste
SEGRETO_DEI_TEST = "segreto-dei-test-lungo-almeno-trentadue-caratteri"
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost:5432/test")
os.environ.setdefault("JWT_SECRET", SEGRETO_DEI_TEST)

from pydantic import ValidationError  # noqa: E402

from src.config import Settings  # noqa: E402

PRODUZIONE_VERA = {
    "environment": "production",
    "debug": False,
    "database_url": "postgresql+asyncpg://app:pw@db.interno:5432/lipari",
    "jwt_secret": "p" * 48,
}
VALORI_DI_SVILUPPO = {
    "DEBUG=true": {"debug": True},
    "database su localhost": {"database_url": "postgresql+asyncpg://u:p@localhost:5432/x"},
    "database su 127.0.0.1": {"database_url": "postgresql+asyncpg://u:p@127.0.0.1:5432/x"},
    "segreto dei test": {"jwt_secret": SEGRETO_DEI_TEST},
}


def respinta(**valori: object) -> bool:
    try:
        Settings(_env_file=None, **valori)
    except ValidationError:
        return True
    return False


def main() -> None:
    respinti = 0
    for nome, valore in VALORI_DI_SVILUPPO.items():
        esito = respinta(**(PRODUZIONE_VERA | valore))
        respinti += esito
        print(f"  {nome:<24} {'respinto' if esito else 'ACCETTATO'}")
    insieme: dict[str, object] = dict(PRODUZIONE_VERA)
    for valore in VALORI_DI_SVILUPPO.values():
        insieme |= valore
    tutti = respinta(**insieme)
    print(f"Valori di sviluppo respinti in produzione: {respinti} su {len(VALORI_DI_SVILUPPO)}")
    print(f"Produzione vera accettata: {'sì' if not respinta(**PRODUZIONE_VERA) else 'NO'}")
    print(f"Tutti insieme respinti in un solo avvio: {'sì' if tutti else 'no'}")


if __name__ == "__main__":
    main()
