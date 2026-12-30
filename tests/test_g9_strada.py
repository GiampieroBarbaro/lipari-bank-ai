# tests/test_g9_strada.py — la categorizzazione chiede chi sei, e il costo porta il suo nome
from collections.abc import AsyncIterator, Iterator

import httpx2
import instructor
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from src.api.categorize import get_categorize_service
from src.auth.deps import get_current_user
from src.auth.tokens import create_access_token
from src.db.models import LlmCall
from src.db.session import AsyncSessionLocal, engine
from src.llm.factory import get_instructor
from src.main import app
from tests.finti import Registro, chiamata, completion, openai_finto

CORPO = {"description": "Bonifico Enel Energia bolletta", "amount": 85.5}
RISPOSTA = {
    "category": "UTILITIES",
    "subcategory": "ENERGY",
    "confidence": 0.9,
    "reasoning": "Enel",
}


@pytest.fixture(autouse=True)
async def registro_vuoto() -> AsyncIterator[None]:
    await engine.dispose()
    async with engine.begin() as c:
        await c.execute(text("TRUNCATE llm_calls CASCADE"))
    yield


@pytest.fixture(autouse=True)
def override_ripristinati() -> Iterator[None]:
    prima = dict(app.dependency_overrides)
    yield
    app.dependency_overrides.clear()
    app.dependency_overrides.update(prima)


@pytest.fixture
def modello() -> Registro:
    """Il servizio vero, con il login vero e il registro vero: finto è solo il modello."""
    reg = Registro()

    def gestore(r: httpx2.Request) -> httpx2.Response:
        reg.annota(r)
        return completion(None, tool_calls=[chiamata("c1", "CategorizeResponse", RISPOSTA)])

    app.dependency_overrides.pop(get_current_user, None)  # il Marco dei test, senza token, no
    app.dependency_overrides.pop(get_categorize_service, None)  # la regola a parole chiave, no
    app.dependency_overrides[get_instructor] = lambda: instructor.from_openai(openai_finto(gestore))
    return reg


async def test_senza_token_401_e_il_modello_non_si_chiama(modello: Registro) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        senza = await c.post("/api/ai/categorize", json=CORPO)
        falso = await c.post(
            "/api/ai/categorize", json=CORPO, headers={"Authorization": "Bearer non-un-token"}
        )
    assert senza.status_code == falso.status_code == 401
    assert modello.richieste == []  # niente speso: il rifiuto arriva prima del modello
    async with AsyncSessionLocal() as s:
        assert (await s.scalars(select(LlmCall))).all() == []


async def test_il_costo_porta_il_nome_di_chi_ha_chiesto(modello: Registro) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        for utente, ruolo in (("mbianchi", "operator"), ("grossi", "compliance_lead")):
            tok = create_access_token(utente, ruolo)
            r = await c.post(
                "/api/ai/categorize", json=CORPO, headers={"Authorization": f"Bearer {tok}"}
            )
            assert r.status_code == 200 and r.json()["category"] == "UTILITIES"
    async with AsyncSessionLocal() as s:
        righe = (await s.scalars(select(LlmCall))).all()
    # una riga per chiamata, ognuna con il suo nome: nessuna spesa senza responsabile
    assert sorted((r.endpoint, r.username) for r in righe) == [
        ("categorize", "grossi"),
        ("categorize", "mbianchi"),
    ]
    assert all(r.tokens == 120 and r.cost_eur > 0 for r in righe)
