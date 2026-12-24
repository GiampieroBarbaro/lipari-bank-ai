# tests/test_g3_strada_2.py — il movimento e il saldo: tutti e due, o nessuno dei due
from collections.abc import AsyncIterator
from datetime import date
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from scripts import seed_accounts
from src.db.repos import MovementRepository
from src.db.session import AsyncSessionLocal, engine
from src.main import app

PRINCIPALE, _, CONTO_DI_ANNA = (c[0] for c in seed_accounts.CONTI)


@pytest.fixture(autouse=True)
async def tabelle_vuote() -> AsyncIterator[None]:
    # la stessa fixture di tests/test_g3.py: il pool si svuota prima e dopo, le tabelle prima
    await engine.dispose()
    async with engine.begin() as c:
        await c.execute(
            text("TRUNCATE chat_messages, chat_sessions, movements, accounts, customers CASCADE")
        )
    yield
    await engine.dispose()


async def saldo(conto: str) -> Decimal:
    async with AsyncSessionLocal() as s:
        valore = await s.scalar(text("SELECT balance FROM accounts WHERE id = :c"), {"c": conto})
        return Decimal(valore)


async def movimenti(conto: str) -> int:
    async with AsyncSessionLocal() as s:
        q = text("SELECT COUNT(*) FROM movements WHERE account_id = :c")
        return int((await s.execute(q, {"c": conto})).scalar_one())


def client() -> AsyncClient:
    trasporto = ASGITransport(app=app, raise_app_exceptions=False)
    return AsyncClient(transport=trasporto, base_url="http://test")


def un_movimento(importo: str) -> dict[str, str]:
    oggi = str(date.today())
    return {"booking_date": oggi, "description": "Bonifico a Rossi", "amount": importo}


async def test_se_la_seconda_scrittura_fallisce_il_saldo_non_cambia(monkeypatch):
    await seed_accounts.main()
    saldo_prima, movimenti_prima = await saldo(PRINCIPALE), await movimenti(PRINCIPALE)

    # quando va bene: tutte e due le scritture, e il saldo nuovo nella risposta
    async with client() as c:
        ok = await c.post(f"/api/ai/accounts/{PRINCIPALE}/movements", json=un_movimento("-50.00"))
    assert ok.status_code == 201 and ok.json()["balance"] == str(saldo_prima - Decimal("50.00"))
    assert await saldo(PRINCIPALE) == saldo_prima - Decimal("50.00")
    assert await movimenti(PRINCIPALE) == movimenti_prima + 1

    # quando la seconda scrittura cade, dopo che il saldo è già stato aggiornato
    async def cade(self, *args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        raise RuntimeError("il processo muore fra il saldo e il movimento")

    monkeypatch.setattr(MovementRepository, "add", cade)
    async with client() as c:
        r = await c.post(f"/api/ai/accounts/{PRINCIPALE}/movements", json=un_movimento("-70.00"))
    assert r.status_code == 500
    # niente di mezzo: il saldo è quello dopo il primo movimento, e i movimenti sono gli stessi
    assert await saldo(PRINCIPALE) == saldo_prima - Decimal("50.00")
    assert await movimenti(PRINCIPALE) == movimenti_prima + 1


async def test_se_il_commit_fallisce_il_client_lo_sa_e_non_resta_niente(monkeypatch):
    # la decisione della giornata: il commit sta nel service, prima della risposta. Se cade,
    # il client riceve un errore e non un 201 per un movimento che non c'è
    await seed_accounts.main()
    saldo_prima, movimenti_prima = await saldo(PRINCIPALE), await movimenti(PRINCIPALE)

    async def commit_che_cade(self):  # noqa: ANN001, ANN202
        raise RuntimeError("la connessione cade durante il commit")

    monkeypatch.setattr(AsyncSession, "commit", commit_che_cade)
    async with client() as c:
        r = await c.post(f"/api/ai/accounts/{PRINCIPALE}/movements", json=un_movimento("-20.00"))
    assert r.status_code == 500
    monkeypatch.undo()
    assert await saldo(PRINCIPALE) == saldo_prima and await movimenti(PRINCIPALE) == movimenti_prima


async def test_un_importo_con_tre_decimali_si_rifiuta_prima_del_database():
    await seed_accounts.main()
    saldo_prima = await saldo(PRINCIPALE)
    async with client() as c:
        r = await c.post(f"/api/ai/accounts/{PRINCIPALE}/movements", json=un_movimento("-12.345"))
    assert r.status_code == 422 and r.json()["details"][0].startswith("amount:")
    assert await saldo(PRINCIPALE) == saldo_prima  # non arrotondato a 12.35: rifiutato


async def test_il_conto_di_un_altro_portafoglio_non_si_tocca():
    await seed_accounts.main()
    saldo_di_anna = await saldo(CONTO_DI_ANNA)
    async with client() as c:
        r = await c.post(
            f"/api/ai/accounts/{CONTO_DI_ANNA}/movements", json=un_movimento("-100.00")
        )
    assert r.status_code == 404 and r.json()["error"] == "ACCOUNT_NOT_FOUND"
    assert await saldo(CONTO_DI_ANNA) == saldo_di_anna and await movimenti(CONTO_DI_ANNA) == 2
