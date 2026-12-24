# tests/test_g4_strada_3.py — il tetto che non spegne tutto: per operatore, e senza race condition
import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import text

from src.db.repos import SpendRepository
from src.db.session import AsyncSessionLocal, engine
from src.exceptions import BudgetExceededError, LLMProviderError
from src.llm.types import LLMResponse, Message, ToolSpec
from src.observability.budget import SERVIZIO
from src.services.chat_service import ChatService
from src.types.chat import ChatRequest

STIMA = Decimal("0.01")
DOMANDA = ChatRequest(session_id="new", message="Ciao")


class ModelloLento:
    """Un modello finto che impiega un po' a rispondere e costa sempre la stessa cifra: la
    finestra fra il controllo del tetto e la scrittura del costo, che la race condition sfrutta."""

    def __init__(self, costo: Decimal = STIMA, attesa: float = 0.05, cade: bool = False) -> None:
        self.costo, self.attesa, self.cade = costo, attesa, cade
        self.chiamate = 0

    async def complete(
        self, messages: list[Message], max_tokens: int = 500, tools: list[ToolSpec] | None = None
    ) -> LLMResponse:
        self.chiamate += 1
        await asyncio.sleep(self.attesa)
        if self.cade:
            raise LLMProviderError("finto", "il fornitore non risponde")
        return LLMResponse(content="ok", tokens_used=10, cost_eur=self.costo, model="lento")

    async def stream(
        self, messages: list[Message], max_tokens: int = 500
    ) -> AsyncIterator[str | LLMResponse]:
        risposta = await self.complete(messages, max_tokens)
        yield risposta.content
        yield risposta


@pytest.fixture(autouse=True)
async def registro_vuoto() -> AsyncIterator[None]:
    await engine.dispose()
    async with engine.begin() as c:
        await c.execute(text("TRUNCATE daily_spend, chat_messages, chat_sessions CASCADE"))
    yield


async def una_domanda(
    llm: ModelloLento, operatore: str, servizio: Decimal, per_operatore: Decimal
) -> bool:
    """Una richiesta con la sua sessione, come fa FastAPI: True se servita, False se 429."""
    async with AsyncSessionLocal() as s:
        servizio_chat = ChatService(s, llm, "Sei l'assistente.", servizio, per_operatore, STIMA)
        try:
            await servizio_chat.chat(DOMANDA, user_id=operatore)
        except BudgetExceededError:
            return False
        return True


async def registro(operatore: str) -> tuple[Decimal, Decimal]:
    """(speso, in volo) del giorno per una riga del registro."""
    async with AsyncSessionLocal() as s:
        righe = (
            await s.execute(
                text("SELECT spent_eur, reserved_eur FROM daily_spend WHERE user_id = :u"),
                {"u": operatore},
            )
        ).all()
    assert len(righe) == 1
    return Decimal(righe[0][0]), Decimal(righe[0][1])


async def test_venti_richieste_contemporanee_non_sforano_il_tetto():
    """La proprietà della strada: con un tetto da 5 domande, 20 domande nello stesso istante ne
    passano 5, non 20. Il controllo prima-leggi-poi-decidi le avrebbe fatte passare tutte."""
    llm = ModelloLento()
    esiti = await asyncio.gather(
        *(una_domanda(llm, f"op{i}", STIMA * 5, Decimal("1.00")) for i in range(20))
    )
    assert sum(esiti) == 5
    assert llm.chiamate == 5  # i 15 rifiutati non hanno chiamato il modello: niente speso
    assert await registro(SERVIZIO) == (STIMA * 5, Decimal("0"))  # speso = tetto, niente in volo


async def test_un_operatore_al_suo_tetto_non_ferma_gli_altri():
    llm = ModelloLento(attesa=0)
    esiti = [await una_domanda(llm, "mbianchi", Decimal("5.00"), STIMA * 3) for _ in range(4)]
    assert esiti == [True, True, True, False]  # il quarto di mbianchi: il suo tetto

    with pytest.raises(BudgetExceededError) as errore:
        async with AsyncSessionLocal() as s:
            servizio = ChatService(s, llm, "x", Decimal("5.00"), STIMA * 3, STIMA)
            await servizio.chat(DOMANDA, user_id="mbianchi")
    assert errore.value.livello == "operatore" and errore.value.status_code == 429

    assert await una_domanda(llm, "lverdi", Decimal("5.00"), STIMA * 3)  # gli altri lavorano
    # il rifiuto dell'operatore non ha lasciato niente prenotato sul servizio
    assert await registro(SERVIZIO) == (STIMA * 4, Decimal("0"))


async def test_un_errore_del_modello_libera_la_prenotazione():
    llm = ModelloLento(attesa=0, cade=True)
    with pytest.raises(LLMProviderError):
        async with AsyncSessionLocal() as s:
            await ChatService(s, llm, "x", STIMA, STIMA, STIMA).chat(DOMANDA, user_id="mbianchi")
    assert await registro(SERVIZIO) == (Decimal("0"), Decimal("0"))
    # e la domanda dopo trova il margine intero, invece di un 429 per una spesa mai avvenuta
    assert await una_domanda(ModelloLento(attesa=0), "mbianchi", STIMA, STIMA)


async def test_il_costo_vero_sostituisce_la_stima():
    llm = ModelloLento(costo=Decimal("0.0042"), attesa=0)
    assert await una_domanda(llm, "mbianchi", Decimal("5.00"), Decimal("1.00"))
    assert await registro("mbianchi") == (Decimal("0.0042"), Decimal("0"))


async def test_una_stima_piu_alta_del_tetto_non_crea_la_riga():
    async with AsyncSessionLocal() as s:
        oggi = datetime.now(UTC).date()
        prenotata = await SpendRepository(s).reserve(oggi, "mbianchi", STIMA, Decimal("0"))
    assert prenotata is False
