# tests/unit/test_g7_strada_1.py — la soglia la decide il codice, e il muro vale anche lì
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock

import httpx2
import openai
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.agents.deps import Deps
from src.agents.loop import run_agent
from src.agents.tools import NON_DISPONIBILE, BonificoEsteroArgs, build_tools_for
from src.auth.deps import UserContext
from src.db.models import Movement
from src.exceptions import LLMProviderError
from tests.conftest import CLIENTE_ALTRUI, CLIENTE_DI_MARCO, CONTO_DI_MARCO


async def test_la_soglia_del_bonifico_la_decide_il_tool_non_il_modello(
    deps_reali: Deps, session: AsyncSession, marco: UserContext
) -> None:
    """La proprietà della strada: dalla regola di sportello all'esito, nessun numero passa dal
    modello. 15.000 di soglia, 10.000 se nei 30 giorni prima il conto ha già mandato bonifici
    verso l'elenco, e un conto fuori portafoglio non riceve nemmeno l'esito."""
    valuta = next(
        t for t in build_tools_for(marco, deps_reali) if t.name == "valuta_bonifico_estero"
    )

    def bonifico(paese: str, importo: str, cliente: str = CLIENTE_DI_MARCO) -> BonificoEsteroArgs:
        return BonificoEsteroArgs(customer_id=cliente, paese=paese, importo=Decimal(importo))

    venezuela = await valuta.run(bonifico("Venezuela", "25000"))
    assert "Soglia applicabile: 15000 EUR" in venezuela and "ESITO: sopra soglia" in venezuela
    # il tool dice anche il passo dopo, con l'IBAN che il modello non ha dovuto indovinare
    assert f"conto {CONTO_DI_MARCO} (apri_segnalazione_compliance)" in venezuela
    assert "sotto soglia" in await valuta.run(bonifico("Panama", "12000"))
    assert "non è nell'elenco" in await valuta.run(bonifico("Francia", "50000"))

    # un bonifico verso Panama cinque giorni fa: la soglia scende, e 12.000 non passano più
    session.add(
        Movement(
            account_id=CONTO_DI_MARCO,
            booking_date=date.today() - timedelta(days=5),
            description="Bonifico estero verso Panama",
            amount=Decimal("-9800.00"),
        )
    )
    await session.commit()
    panama = await valuta.run(bonifico("Panama", "12000"))
    assert "negli ultimi 30 giorni: 1" in panama and "Soglia applicabile: 10000 EUR" in panama
    assert "ESITO: sopra soglia" in panama

    # il muro: per il cliente di un altro portafoglio, nessun esito
    assert await valuta.run(bonifico("Venezuela", "25000", CLIENTE_ALTRUI)) == NON_DISPONIBILE


async def test_il_fornitore_giu_e_un_502_dichiarato_non_un_500() -> None:
    """Rilievo della revisione, visto dal vivo con Ollama spento: l'errore dell'SDK usciva da
    run_agent così com'era, e l'endpoint rispondeva 500. Ora è LLMProviderError, cioè 502."""
    client = AsyncMock()
    client.chat.completions.create.side_effect = openai.APIConnectionError(
        request=httpx2.Request("POST", "http://localhost:11434/v1/chat/completions")
    )
    with pytest.raises(LLMProviderError):
        await run_agent(
            messaggi=[{"role": "user", "content": "saldo?"}],
            tools=[],
            client=client,
            model="gpt-4o-mini",
        )
