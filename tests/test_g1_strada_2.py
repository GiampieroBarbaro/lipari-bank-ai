# tests/test_g1_strada_2.py — in produzione i valori di sviluppo non passano, in sviluppo sì
import pytest
from pydantic import ValidationError

from src.config import Settings, spiega
from src.sviluppo import SEGRETO_DEI_TEST

# tre valori che sulla macchina di uno sviluppatore sono normali
DI_SVILUPPO = {
    "debug": True,
    "database_url": "postgresql+asyncpg://lipari:pw-locale@localhost:5432/lipari_ai",
    "jwt_secret": SEGRETO_DEI_TEST,
}


def test_in_produzione_i_valori_di_sviluppo_sono_respinti_tutti_insieme():
    with pytest.raises(ValidationError) as e:
        Settings(_env_file=None, environment="production", **DI_SVILUPPO)
    messaggio = spiega(e.value)
    assert "DEBUG: valore non valido" in messaggio
    assert "DATABASE_URL: valore non valido" in messaggio and "localhost" in messaggio
    assert "JWT_SECRET: valore non valido" in messaggio
    # nessun valore esce, nemmeno nell'errore grezzo. Si cerca un pezzo e non il valore intero:
    # Pydantic accorcia i valori lunghi con «...», e il valore intero non comparirebbe comunque
    grezzo = str(e.value)
    assert SEGRETO_DEI_TEST[:12] not in grezzo and "postgresql+asyncpg" not in grezzo
    assert "pw-locale" not in messaggio


def test_gli_stessi_valori_vanno_bene_in_sviluppo_e_una_produzione_vera_parte():
    Settings(_env_file=None, environment="development", **DI_SVILUPPO)
    Settings(
        _env_file=None,
        environment="production",
        debug=False,
        database_url="postgresql+asyncpg://app:pw@db.interno:5432/lipari",
        jwt_secret="p" * 48,
    )
