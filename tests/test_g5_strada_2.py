# tests/test_g5_strada_2.py — il codice esatto che la ricerca vettoriale perde, e le parole trovano
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy import text

from src.db.session import AsyncSessionLocal, engine
from src.services.ingest_service import IngestService
from src.services.rag_service import RIFIUTO, RAGService
from src.services.retrieval_service import RetrievalResult, RetrievalService, codici, fondi
from src.types.advice import AdviceRequest
from tests.finti import ModelloFisso, embedder_finto, vettore

CARTA = Path("data/docs/condizioni_carta_credito.md").read_text(encoding="utf-8")
COMMISSIONI = Path("data/docs/commissioni_bonifico.md").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
async def indice() -> AsyncIterator[None]:
    await engine.dispose()
    async with engine.begin() as c:
        await c.execute(text("TRUNCATE document_chunks"))
    async with AsyncSessionLocal() as s:
        await IngestService(s, embedder_finto()).ingest("condizioni_carta_credito", CARTA)
        await IngestService(s, embedder_finto()).ingest("commissioni_bonifico", COMMISSIONI)
    yield


async def test_un_codice_esatto_porta_il_suo_passaggio_anche_sotto_la_soglia():
    """La proprietà della strada: «BLC-118» è nel documento della carta, ma il suo vettore è
    lontano da quello di un passaggio lungo. La ricerca vettoriale non lo trova sopra la soglia;
    quella ibrida lo mette primo, e dice che lo hanno trovato le parole."""
    domanda = "BLC-118"
    async with AsyncSessionLocal() as s:
        recupero = RetrievalService(s)
        solo_vettore = await recupero.search(vettore(domanda))
        ibrida = await recupero.search_ibrida(domanda, vettore(domanda))
    assert all("BLC-118" not in p.content for p in solo_vettore)
    assert ibrida[0].document_id == "condizioni_carta_credito"
    assert "BLC-118" in ibrida[0].content and ibrida[0].trovato_per in {"parole", "entrambi"}


async def test_senza_codici_la_ricerca_resta_quella_di_prima():
    domanda = "Quanto costa un bonifico SEPA online?"
    async with AsyncSessionLocal() as s:
        recupero = RetrievalService(s)
        prima = await recupero.search(vettore(domanda))
        dopo = await recupero.search_ibrida(domanda, vettore(domanda))
    assert prima and dopo == prima  # le domande in prosa non devono peggiorare


async def test_un_codice_che_non_esiste_non_porta_niente_e_il_modello_non_parte():
    modello = ModelloFisso("non dovrebbe servire")
    async with AsyncSessionLocal() as s:
        servizio = RAGService(RetrievalService(s), embedder_finto(), modello, "PROMPT")
        esito = await servizio.advise(AdviceRequest(question="Cosa dice la procedura XYZ-999?"))
    assert esito.citations == [] and modello.ricevuti == []


async def test_l_advisor_riceve_il_passaggio_trovato_per_codice():
    modello = ModelloFisso("Il blocco ha codice pratica BLC-118 [fonte-1].")
    async with AsyncSessionLocal() as s:
        servizio = RAGService(RetrievalService(s), embedder_finto(), modello, "PROMPT")
        esito = await servizio.advise(AdviceRequest(question="Cos'è la pratica BLC-118?"))
    assert "BLC-118" in modello.ricevuti[0][1].content
    assert esito.citations[0].document_id == "condizioni_carta_credito"


def test_la_fusione_conta_le_posizioni_non_i_punteggi():
    def p(i: str, sim: float) -> RetrievalResult:
        return RetrievalResult(chunk_id=i, document_id=i, content=i, similarity=sim)

    # «a» è primo per vicinanza, «b» è primo per parole e secondo per vicinanza: vince «b»,
    # perché sta in alto in tutte e due le liste. «c» è sotto la soglia e nessuna parola lo
    # trova: resta fuori.
    fusi = fondi([p("a", 0.9), p("b", 0.5), p("c", 0.1)], [p("b", 0.5)], top_k=5, soglia=0.35)
    assert [x.chunk_id for x in fusi] == ["b", "a"]
    assert fusi[0].trovato_per == "entrambi" and fusi[1].trovato_per == "vettore"
    assert codici("vedi prc-2047 e AML-07, poi PRC-2047") == ["PRC-2047", "AML-07"]


async def test_una_risposta_senza_fonti_diventa_il_rifiuto():
    """Rilievo della revisione: con un modello che dimentica i marcatori, la risposta usciva senza
    citazioni e con un importo sbagliato. Una risposta che non si può verificare non esce."""
    modello = ModelloFisso("Online costa €100.00.")  # nessun [fonte-N], e l'importo è sbagliato
    async with AsyncSessionLocal() as s:
        servizio = RAGService(RetrievalService(s), embedder_finto(), modello, "PROMPT")
        domanda = AdviceRequest(question="Quanto costa un bonifico SEPA online?")
        esito = await servizio.advise(domanda)
    assert modello.ricevuti  # il modello è stato chiamato: il recupero aveva trovato qualcosa
    assert esito.answer == RIFIUTO and esito.citations == []
