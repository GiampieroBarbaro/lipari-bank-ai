# tests/unit/test_g8_strada.py — si firma solo ciò che può succedere, e la firma dice se è successo
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.db.models import AgentRunState, ComplianceAlert, Customer
from tests.banco_app import crea_app, prepara_db
from tests.conftest import CLIENTE_DI_MARCO, CONTO_ALTRUI, risposta
from tests.unit.test_g8 import SEGNALA_25K, chiede

SEGNALA_ALTRUI_25K = SEGNALA_25K.replace("IT60X0542811101000000123", CONTO_ALTRUI)
INVENTATO = "IT60SAGL00000123456789"  # quello che qwen2.5:7b ha scritto dal vivo


@pytest.fixture
async def fabbrica(tmp_path: Path) -> async_sessionmaker[AsyncSession]:
    return await prepara_db(tmp_path / "banca.db")


@pytest.fixture
async def client(
    fabbrica: async_sessionmaker[AsyncSession], modello: AsyncMock
) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=crea_app(fabbrica, modello)), base_url="http://test"
    ) as c:
        yield c


@pytest.fixture
def modello() -> AsyncMock:
    return AsyncMock()


async def _conta(fabbrica: async_sessionmaker[AsyncSession], tabella: type[Any]) -> int:
    async with fabbrica() as s:
        return await s.scalar(select(func.count()).select_from(tabella)) or 0


async def _chiedi(client: httpx.AsyncClient) -> dict[str, Any]:
    r = await client.post(
        "/api/ai/agent", headers={"X-Utente": "mbianchi"}, json={"message": "segnala"}
    )
    assert r.status_code == 200
    corpo: dict[str, Any] = r.json()
    return corpo


async def test_si_firma_solo_cio_che_puo_succedere_e_la_firma_dice_se_e_successo(
    client: httpx.AsyncClient, modello: AsyncMock, fabbrica: async_sessionmaker[AsyncSession]
) -> None:
    """La proprietà della strada, in tre tempi.
    1. Un conto inventato o di un altro portafoglio non arriva a nessun approvatore: nessun run
       in attesa, nessuna firma possibile, e il tool lo rifiuta subito come sempre.
    2. Un'azione approvata ed eseguita lascia, accanto alla firma, «eseguita» con la pratica.
    3. Un'azione approvata che nel frattempo non è più possibile (il cliente è passato a un altro
       portafoglio) lascia «non eseguita»: la firma non si legge più come un'azione avvenuta."""
    # 1. l'IBAN inventato e il conto di Anna Greco: niente da firmare
    for argomenti in (
        SEGNALA_25K.replace("IT60X0542811101000000123", INVENTATO),
        SEGNALA_ALTRUI_25K,
    ):
        modello.chat.completions.create.side_effect = [
            chiede(("apri_segnalazione_compliance", argomenti)),
            risposta(testo="Il conto non risulta nel portafoglio."),
        ]
        corpo = await _chiedi(client)
        assert corpo["stopped_by"] == "model"  # non "awaiting_approval"
    assert await _conta(fabbrica, AgentRunState) == 0
    assert await _conta(fabbrica, ComplianceAlert) == 0

    # 2. il conto di Marco: si ferma, Giulia approva, e la firma dice «eseguita»
    modello.chat.completions.create.side_effect = [
        chiede(("apri_segnalazione_compliance", SEGNALA_25K)),
        risposta(testo="Segnalazione aperta."),
    ]
    eseguito = await _chiedi(client)
    assert eseguito["stopped_by"] == "awaiting_approval"
    r = await client.post(
        f"/api/ai/agent/{eseguito['run_id']}/approve", headers={"X-Utente": "grossi"}
    )
    assert r.status_code == 200
    stato = (
        await client.get(f"/api/ai/agent/{eseguito['run_id']}", headers={"X-Utente": "grossi"})
    ).json()
    [esito] = stato["decisions"][-1]["risultato"]
    assert esito["esito"] == "eseguita" and esito["ricevuta"].startswith("Segnalazione ")
    assert await _conta(fabbrica, ComplianceAlert) == 1

    # 3. sospeso con un altro importo, poi il cliente cambia portafoglio, poi Giulia approva
    modello.chat.completions.create.side_effect = [
        chiede(("apri_segnalazione_compliance", SEGNALA_25K.replace('"25000"', '"26000"'))),
        risposta(testo="Non è stato possibile."),
    ]
    sospeso = await _chiedi(client)
    assert sospeso["stopped_by"] == "awaiting_approval"
    async with fabbrica() as s:
        await s.execute(
            update(Customer).where(Customer.id == CLIENTE_DI_MARCO).values(operator="pgalli")
        )
        await s.commit()
    r = await client.post(
        f"/api/ai/agent/{sospeso['run_id']}/approve", headers={"X-Utente": "grossi"}
    )
    assert r.status_code == 200
    stato = (
        await client.get(f"/api/ai/agent/{sospeso['run_id']}", headers={"X-Utente": "grossi"})
    ).json()
    [esito] = stato["decisions"][-1]["risultato"]
    assert (esito["esito"], esito["ricevuta"]) == ("non eseguita", None)
    assert await _conta(fabbrica, ComplianceAlert) == 1  # il muro ha tenuto, anche dopo la firma
