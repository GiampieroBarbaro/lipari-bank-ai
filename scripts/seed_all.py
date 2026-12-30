# scripts/seed_all.py — il sistema parte popolato: utenti, conti, documenti. Solo sviluppo.
"""Il servizio `seed` del compose. Si lancia a ogni `docker compose up`, quindi è idempotente:
utenti e conti si saltano da soli se ci sono, e l'indice si ricostruisce solo se è vuoto.

uv run python -m scripts.seed_all            # SEED_REINDEX=1 per reindicizzare comunque
"""

import asyncio
import os

from sqlalchemy import func, select

from evals.ingest_fixtures import main as indicizza
from scripts.seed_accounts import main as seed_accounts
from scripts.seed_users import main as seed_users
from src.config import settings
from src.db.models import DocumentChunk
from src.db.session import AsyncSessionLocal, engine


async def _passaggi_indicizzati() -> int:
    async with AsyncSessionLocal() as session:
        return await session.scalar(select(func.count()).select_from(DocumentChunk)) or 0


def chiave_utilizzabile(chiave: str) -> bool:
    """Vuota, o il segnaposto di .env.example: gli embedding non si possono calcolare."""
    return bool(chiave) and "..." not in chiave


async def main() -> None:
    await seed_users()  # Marco, Giulia e Lucia: salta chi c'è già
    await seed_accounts()  # i due clienti, i tre conti e i loro movimenti: idem
    # l'indicizzazione è la sola parte che paga, perché calcola gli embedding: si fa se
    # l'indice è vuoto, e con la cache davanti un secondo giro non ripaga i passaggi uguali
    if await _passaggi_indicizzati() and os.environ.get("SEED_REINDEX") != "1":
        print("Indice già popolato: niente da fare (SEED_REINDEX=1 per reindicizzare).")
    elif not (settings.llm_base_url or chiave_utilizzabile(settings.openai_api_key)):
        # con LLM_BASE_URL (Ollama) gli embedding non chiedono una chiave
        # il sistema parte lo stesso: sonde, login e conti non pagano. Advice e agente
        # risponderanno 503 finché la chiave non c'è; poi `docker compose run --rm seed`
        print(
            "Indice NON costruito: OPENAI_API_KEY è vuota o è il segnaposto di .env.example. "
            "Mettila nel .env e lancia `docker compose run --rm seed`."
        )
    else:
        await indicizza()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
