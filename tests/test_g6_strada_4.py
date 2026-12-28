# tests/test_g6_strada_4.py — il tempo massimo per fase: chi salta lo dice, chi serve cade presto
import asyncio
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text

from src.db.session import AsyncSessionLocal, engine
from src.exceptions import LLMProviderError
from src.llm.embedding_client import EmbeddingClient
from src.llm.rewriter import QueryRewriter
from src.llm.types import LLMResponse, Message, ToolSpec
from src.services.ingest_service import IngestService
from src.services.rag_service import SENZA_TETTI, RAGService, TettiFasi
from src.services.retrieval_service import RetrievalService
from tests.finti import MARCO, ModelloFisso, embedder_finto, riscrittore_spento

PUBBLICO = """# Bonifici verso l'estero
Le operazioni verso il Venezuela seguono le regole dei bonifici extra-SEPA: costo €15.00.
"""
DOMANDA = "bonifici estero Venezuela costo"
TETTI = TettiFasi(riscrittura_s=0.2, embedding_s=0.5, recupero_s=2.0)


class Muto:
    """Un fornitore che non risponde mai: la chiamata resta appesa finché qualcuno la cancella."""

    def __init__(self) -> None:
        self.chiamate = 0

    async def complete(
        self, messages: list[Message], max_tokens: int = 500, tools: list[ToolSpec] | None = None
    ) -> LLMResponse:
        self.chiamate += 1
        await asyncio.Event().wait()
        raise AssertionError("non ci si arriva")

    async def stream(
        self, messages: list[Message], max_tokens: int = 500
    ) -> AsyncIterator[str | LLMResponse]:
        yield await self.complete(messages)


class EmbedderMuto(EmbeddingClient):
    def __init__(self) -> None:
        pass

    async def embed(self, texts: list[str]) -> list[list[float]]:
        await asyncio.Event().wait()
        return []


@pytest.fixture(autouse=True)
async def corpus() -> AsyncIterator[None]:
    await engine.dispose()
    async with engine.begin() as c:
        await c.execute(text("TRUNCATE document_chunks"))
    async with AsyncSessionLocal() as s:
        await IngestService(s, embedder_finto()).ingest("bonifici_estero", PUBBLICO)
    yield


async def test_una_riscrittura_appesa_si_salta_e_la_risposta_lo_dice():
    """La proprietà della strada: con il riscrittore appeso la risposta arriva entro il suo
    tetto, cerca con la domanda originale e lo dichiara. Senza il tetto la domanda resterebbe
    appesa, e wait_for farebbe cadere il test."""
    riscrittore = Muto()
    generatore = ModelloFisso("Costano €15.00 [fonte-1].")
    async with AsyncSessionLocal() as s:
        servizio = RAGService(
            RetrievalService(s),
            embedder_finto(),
            generatore,
            QueryRewriter(riscrittore, "PROMPT"),
            "PROMPT",
            TETTI,
        )
        esito = await asyncio.wait_for(servizio.advise(DOMANDA, MARCO), timeout=2)
    assert esito.fasi_saltate == ["riscrittura"]
    assert esito.rewritten_query == DOMANDA  # si è cercato con l'originale
    assert esito.citations and esito.citations[0].document_id == "bonifici_estero"
    assert generatore.ricevuti  # la risposta c'è: la fase saltata era facoltativa


async def test_senza_tetti_la_stessa_domanda_resta_appesa():
    """Il comportamento del cancello, misurato: con SENZA_TETTI decide il fornitore."""
    async with AsyncSessionLocal() as s:
        servizio = RAGService(
            RetrievalService(s),
            embedder_finto(),
            ModelloFisso("x"),
            QueryRewriter(Muto(), "PROMPT"),
            "PROMPT",
            SENZA_TETTI,
        )
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(servizio.advise(DOMANDA, MARCO), timeout=0.5)


async def test_un_embedding_appeso_e_un_502_entro_il_suo_tetto():
    async with AsyncSessionLocal() as s:
        servizio = RAGService(
            RetrievalService(s), EmbedderMuto(), ModelloFisso("x"), riscrittore_spento(), "P", TETTI
        )
        with pytest.raises(LLMProviderError):
            await asyncio.wait_for(servizio.advise(DOMANDA, MARCO), timeout=2)


async def test_anche_il_ripiego_per_errore_si_dichiara_e_non_va_in_cache():
    class Rotto(ModelloFisso):
        async def complete(
            self,
            messages: list[Message],
            max_tokens: int = 500,
            tools: list[ToolSpec] | None = None,
        ) -> LLMResponse:
            raise LLMProviderError("openai", "503")

    riscrittore = QueryRewriter(Rotto("x"), "PROMPT")
    async with AsyncSessionLocal() as s:
        servizio = RAGService(
            RetrievalService(s), embedder_finto(), ModelloFisso("ok [fonte-1]"), riscrittore, "P"
        )
        esito = await servizio.advise(DOMANDA, MARCO)
    assert esito.fasi_saltate == ["riscrittura"]
    assert await riscrittore.rewrite_con_esito(DOMANDA) == (DOMANDA, True)  # non in cache: riprova
