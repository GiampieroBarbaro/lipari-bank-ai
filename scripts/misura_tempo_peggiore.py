# scripts/misura_tempo_peggiore.py — quanto aspetta /advice quando il fornitore non risponde
"""Il fornitore giù, simulato davvero: un server TCP in locale che accetta la connessione e non
risponde mai. L'SDK di OpenAI ci parla come a un fornitore vero, con il suo timeout e i suoi
tentativi, e la misura dice quanto dura una domanda prima di finire, senza e con i tetti per fase.

    uv run python -m scripts.misura_tempo_peggiore                  # timeout SDK: 20 s
    uv run python -m scripts.misura_tempo_peggiore --timeout-sdk 4  # più veloce, stessa forma

Nessuna chiave, nessuna spesa, nessun database: la domanda si ferma prima del recupero.
"""

import argparse
import asyncio
import time

from openai import AsyncOpenAI

from src.auth.deps import UserContext
from src.config import EMBEDDING_DIM
from src.db.session import AsyncSessionLocal, engine
from src.exceptions import AppError
from src.llm.embedding_client import EmbeddingClient
from src.llm.openai_provider import OpenAIProvider
from src.llm.prompt import load_prompt
from src.llm.rewriter import QueryRewriter
from src.services.rag_service import SENZA_TETTI, RAGService, TettiFasi
from src.services.retrieval_service import RetrievalService

MARCO = UserContext(username="mbianchi", role="operator")


async def muto(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """Il fornitore giù: accetta la connessione, legge, e non risponde mai."""
    try:
        await reader.read(-1)
    finally:
        writer.close()


async def una_domanda(porta: int, timeout_sdk: float, tetti: TettiFasi) -> tuple[float, str]:
    client = AsyncOpenAI(
        base_url=f"http://127.0.0.1:{porta}/v1",
        api_key="sk-finto",
        timeout=timeout_sdk,
        max_retries=2,  # come la factory
    )
    llm = OpenAIProvider(client, "gpt-4o-mini")
    embedder = EmbeddingClient(client, "text-embedding-3-small", EMBEDDING_DIM)
    riscrittore = QueryRewriter(llm, load_prompt("rewrite_system_v1"))
    inizio = time.perf_counter()
    async with AsyncSessionLocal() as s:  # la sessione non si apre: ci si ferma prima del recupero
        servizio = RAGService(RetrievalService(s), embedder, llm, riscrittore, "PROMPT", tetti)
        try:
            await servizio.advise("ven ok?", MARCO)
            esito = "risposta"
        except AppError as e:
            esito = f"{e.status_code} {e.code}"
    return time.perf_counter() - inizio, esito


async def main(timeout_sdk: float) -> None:
    server = await asyncio.start_server(muto, "127.0.0.1", 0)
    porta = server.sockets[0].getsockname()[1]
    tetti = TettiFasi.da_configurazione()
    print(f"fornitore muto su 127.0.0.1:{porta}; timeout SDK {timeout_sdk} s, 2 tentativi in più")
    print(
        f"tetti per fase: riscrittura {tetti.riscrittura_s} s, embedding {tetti.embedding_s} s, "
        f"recupero {tetti.recupero_s} s\n"
    )
    casi = (("senza tetti (cancello)", SENZA_TETTI), ("con i tetti (strada 4)", tetti))
    for nome, scelta in casi:
        durata, esito = await una_domanda(porta, timeout_sdk, scelta)
        print(f"{nome:<24} {durata:6.1f} s   {esito}")
    server.close()
    await engine.dispose()


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--timeout-sdk", type=float, default=20.0)
    asyncio.run(main(a.parse_args().timeout_sdk))
