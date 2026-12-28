# src/services/rag_service.py — la pipeline a fasi: riscrivi, cerca per ruolo, genera, misura
import asyncio
import logging
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from decimal import Decimal

from src.auth.deps import UserContext
from src.config import settings
from src.exceptions import AppError, LLMProviderError
from src.llm.client import LLMProvider
from src.llm.embedding_client import EmbeddingClient
from src.llm.rewriter import QueryRewriter
from src.llm.types import Message
from src.services.retrieval_service import RetrievalResult, RetrievalService
from src.types.advice import AdviceResponse, Citation

logger = logging.getLogger(__name__)

RIFIUTO = "Non ho trovato informazioni sufficienti nei documenti disponibili."
MARCATORE = re.compile(r"\[fonte-(\d+)\]")


def contesto(passaggi: list[RetrievalResult]) -> str:
    """I passaggi etichettati: senza etichette, il modello non sa quale citare."""
    return "\n\n".join(
        f"[fonte-{i}] (documento: {p.document_id})\n{p.content}"
        for i, p in enumerate(passaggi, start=1)
    )


def citazioni(risposta: str, passaggi: list[RetrievalResult]) -> list[Citation]:
    """Le fonti che la risposta cita davvero, una volta ciascuna, nell'ordine in cui compaiono."""
    usati: list[Citation] = []
    visti: set[tuple[str, str]] = set()
    for numero in MARCATORE.findall(risposta):
        indice = int(numero) - 1
        if not 0 <= indice < len(passaggi):
            continue  # un marcatore inventato non diventa una fonte
        p = passaggi[indice]
        if (p.document_id, p.content) in visti:
            continue
        visti.add((p.document_id, p.content))
        usati.append(
            Citation(
                document_id=p.document_id,
                chunk_id=p.chunk_id,
                excerpt=p.content[:200],
                similarity=p.similarity,
            )
        )
    return usati


@dataclass
class Fasi:
    """Millisecondi per fase, per il log strutturato della richiesta."""

    rewrite_ms: int = 0
    embedding_ms: int = 0
    retrieval_ms: int = 0
    prompt_ms: int = 0
    llm_ms: int = 0
    used_fallback: bool = False

    @property
    def total_ms(self) -> int:
        return (
            self.rewrite_ms + self.embedding_ms + self.retrieval_ms + self.prompt_ms + self.llm_ms
        )


@dataclass(frozen=True)
class TettiFasi:
    """Strada 4: quanto può durare ogni fase, retry dell'SDK compresi. None = nessun tetto.

    La generazione ha il suo, TIMEOUT_GENERAZIONE_S, che c'era già. La somma dei tetti è il tempo
    peggiore di una risposta: è il numero da dare al cliente, non il timeout dell'SDK per tre.
    """

    riscrittura_s: float | None = None
    embedding_s: float | None = None
    recupero_s: float | None = None

    @classmethod
    def da_configurazione(cls) -> "TettiFasi":
        return cls(
            settings.rewrite_timeout_s, settings.embedding_timeout_s, settings.retrieval_timeout_s
        )


SENZA_TETTI = TettiFasi()  # il comportamento del cancello: decidono il timeout e i retry dell'SDK


@dataclass
class Generazione:
    """Cosa esce dalla generazione. Quando il modello non si chiama, zero è il costo vero."""

    testo: str
    tokens_used: int = 0
    cost_eur: Decimal = Decimal("0")
    degradata: bool = False


@contextmanager
def _cronometro(fasi: Fasi, campo: str) -> Iterator[None]:
    inizio = time.perf_counter()
    try:
        yield
    finally:
        setattr(fasi, campo, int((time.perf_counter() - inizio) * 1000))


class RAGService:
    """Riscrive, recupera per ruolo, genera, e misura ogni fase."""

    TIMEOUT_GENERAZIONE_S: float = 10

    def __init__(
        self,
        retrieval: RetrievalService,
        embedder: EmbeddingClient,
        llm: LLMProvider,
        rewriter: QueryRewriter,
        prompt: str,
        tetti: TettiFasi | None = None,
    ) -> None:
        self.tetti = tetti if tetti is not None else TettiFasi.da_configurazione()
        self.retrieval = retrieval
        self.embedder = embedder
        self.llm = llm
        self.rewriter = rewriter
        self.prompt = prompt
        if settings.llm_base_url:
            # in locale con Ollama una risposta su CPU dura più di 10 secondi: con il tetto del
            # Blueprint ogni domanda finirebbe nella degradazione. Il tetto è quello della factory
            self.TIMEOUT_GENERAZIONE_S = settings.llm_timeout_s

    async def advise(self, question: str, user: UserContext) -> AdviceResponse:
        fasi = Fasi()
        saltate: list[str] = []

        with _cronometro(fasi, "rewrite_ms"):
            try:
                # facoltativa: fuori tempo si cerca con la domanda com'è, e lo si dice
                async with asyncio.timeout(self.tetti.riscrittura_s):
                    search_query, saltata = await self.rewriter.rewrite_con_esito(question)
                if saltata:  # modello in errore o guardia che scarta: si dice anche questo
                    saltate.append("riscrittura")
            except TimeoutError:
                tetto = self.tetti.riscrittura_s
                logger.warning("riscrittura_fuori_tempo", extra={"tetto_s": tetto})
                search_query = question  # e la cache resta vuota: la prossima volta si riprova
                saltate.append("riscrittura")

        with _cronometro(fasi, "embedding_ms"):
            try:
                # indispensabile: senza vettore non si cerca. Fuori tempo è un 502, subito
                async with asyncio.timeout(self.tetti.embedding_s):
                    query_vec = await self.embedder.embed_one(search_query)
            except TimeoutError as e:
                logger.warning("embedding_fuori_tempo", extra={"tetto_s": self.tetti.embedding_s})
                raise LLMProviderError("embedding", "fuori tempo") from e

        with _cronometro(fasi, "retrieval_ms"):
            try:
                async with asyncio.timeout(self.tetti.recupero_s):
                    chunks = await self.retrieval.search_for_user(query_vec, user.role)
            except TimeoutError as e:
                logger.warning("recupero_fuori_tempo", extra={"tetto_s": self.tetti.recupero_s})
                raise AppError(503, "RETRIEVAL_TIMEOUT", "Ricerca nei documenti fuori tempo") from e

        if chunks:
            with _cronometro(fasi, "prompt_ms"):
                # La riscritta serve al retrieval. Al modello va la domanda dell'utente.
                messaggi = [
                    Message(role="system", content=self.prompt),
                    Message(
                        role="user",
                        content=f"CONTESTO\n{contesto(chunks)}\n\nDOMANDA\n{question}",
                    ),
                ]
            with _cronometro(fasi, "llm_ms"):
                gen = await self._generate_or_degrade(messaggi, chunks)
        else:
            # il rifiuto: niente sopra la soglia, e il modello non si chiama
            gen = Generazione(RIFIUTO)
        fasi.used_fallback = gen.degradata
        if gen.degradata:
            saltate.append("generazione")

        logger.info(
            "advice_completata",
            extra={
                "username": user.username,
                "role": user.role,
                "chunk_count": len(chunks),
                "chunk_ids": [r.chunk_id for r in chunks],  # gli id, mai il testo
                **asdict(fasi),
                "total_ms": fasi.total_ms,
                "fasi_saltate": saltate,
            },
        )
        return AdviceResponse(
            answer=gen.testo,
            citations=[] if RIFIUTO in gen.testo else citazioni(gen.testo, chunks),
            tokens_used=gen.tokens_used,
            cost_eur=float(gen.cost_eur),
            rewritten_query=search_query,
            fasi_saltate=saltate,
        )

    async def _generate_or_degrade(
        self, messaggi: list[Message], chunks: list[RetrievalResult]
    ) -> Generazione:
        try:
            async with asyncio.timeout(self.TIMEOUT_GENERAZIONE_S):
                risposta = await self.llm.complete(messaggi, max_tokens=500)
            return Generazione(risposta.content, risposta.tokens_used, risposta.cost_eur)
        except (LLMProviderError, TimeoutError):
            logger.warning("generator_non_disponibile_fallback_su_chunk")
            estratti = "\n\n".join(
                f"[fonte-{i}] {r.document_id}\n{r.content}"
                for i, r in enumerate(chunks[:3], start=1)
            )
            return Generazione(
                "⚠️ Risposta parziale: il servizio di sintesi non è momentaneamente "
                "disponibile. Di seguito i passaggi dei documenti più pertinenti "
                f"alla tua domanda.\n\n{estratti}",
                degradata=True,
            )
