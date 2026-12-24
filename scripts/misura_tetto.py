# scripts/misura_tetto.py — il tetto sotto carico, misurato: 20 domande nello stesso istante
"""Tetto del servizio 0.05 EUR, ogni domanda costa 0.01 e il modello impiega 0.2 secondi.
Al massimo 5 domande dovrebbero passare. Due forme del controllo, lo stesso carico:

- leggi-poi-decidi (il cancello): si somma lo speso, si confronta col tetto, si chiama il
  modello e solo alla fine si scrive il costo. Le 20 leggono tutte zero, insieme;
- prenotazione atomica (la strada): la stima si prenota con un UPDATE condizionato, prima del
  modello, e il costo vero la sostituisce alla fine.

Nessun modello vero: un finto che aspetta e costa sempre uguale. Gira sul database DI TEST, che
svuota: quello su cui lavori non si tocca.

    uv run python -m scripts.misura_tetto
"""

import asyncio
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from decimal import Decimal

# prima di qualunque import di src: come conftest.py, il database di test e mai quello di sviluppo
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://lipari:lipari@localhost:5432/lipari_ai_test"
)
os.environ.setdefault("JWT_SECRET", "segreto-dei-test-lungo-almeno-trentadue-caratteri")

from sqlalchemy import text  # noqa: E402

from src.db.repos import ChatRepository  # noqa: E402
from src.db.session import AsyncSessionLocal, engine  # noqa: E402
from src.exceptions import RateLimitError  # noqa: E402
from src.llm.types import LLMResponse, Message, ToolSpec  # noqa: E402
from src.observability.cost_tracker import CostTracker  # noqa: E402
from src.services.chat_service import ChatService  # noqa: E402
from src.types.chat import ChatRequest  # noqa: E402

RICHIESTE = 20
TETTO = Decimal("0.05")
COSTO = Decimal("0.01")
ATTESA = 0.2


class ModelloLento:
    async def complete(
        self, messages: list[Message], max_tokens: int = 500, tools: list[ToolSpec] | None = None
    ) -> LLMResponse:
        await asyncio.sleep(ATTESA)
        return LLMResponse(content="ok", tokens_used=10, cost_eur=COSTO, model="lento")

    async def stream(
        self, messages: list[Message], max_tokens: int = 500
    ) -> AsyncIterator[str | LLMResponse]:
        yield await self.complete(messages, max_tokens)


async def svuota() -> None:
    await engine.dispose()
    async with engine.begin() as c:
        await c.execute(text("TRUNCATE daily_spend, chat_messages, chat_sessions CASCADE"))


async def speso() -> Decimal:
    async with AsyncSessionLocal() as s:
        return await CostTracker(ChatRepository(s), TETTO).speso()


async def leggi_poi_decidi(i: int) -> bool:
    """Il controllo del cancello: giusto per una richiesta alla volta."""
    async with AsyncSessionLocal() as s:
        repo = ChatRepository(s)
        try:
            await CostTracker(repo, TETTO).verifica()
        except RateLimitError:
            return False
        risposta = await ModelloLento().complete([])
        chat = await repo.create_session(user_id=f"op{i}")
        await repo.add_message(chat.id, "assistant", risposta.content, cost_eur=risposta.cost_eur)
        await s.commit()
        return True


async def prenotazione(i: int) -> bool:
    """Il controllo della strada: ChatService con il tetto a due livelli."""
    async with AsyncSessionLocal() as s:
        servizio = ChatService(s, ModelloLento(), "x", TETTO, Decimal("1.00"), COSTO)
        try:
            await servizio.chat(ChatRequest(session_id="new", message="Ciao"), user_id=f"op{i}")
        except RateLimitError:
            return False
        return True


async def misura(nome: str, forma: Callable[[int], Awaitable[bool]]) -> None:
    await svuota()
    esiti = await asyncio.gather(*(forma(i) for i in range(RICHIESTE)))
    totale = await speso()
    sforo = (totale - TETTO) / TETTO * 100
    print(
        f"{nome:<22} servite {sum(esiti):>2}/{RICHIESTE}   speso {totale:.2f} EUR   "
        f"sforamento {sforo:+.0f}%"
    )


async def main() -> None:
    print(f"tetto {TETTO} EUR, {RICHIESTE} domande insieme da {COSTO} EUR ciascuna\n")
    await misura("leggi-poi-decidi", leggi_poi_decidi)
    await misura("prenotazione atomica", prenotazione)
    await svuota()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
