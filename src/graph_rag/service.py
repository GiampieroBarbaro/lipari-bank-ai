# src/graph_rag/service.py — grafo e testo insieme: l'unione, e ognuno porta la sua fonte
import asyncio
import re

from pydantic import BaseModel

from src.auth.deps import UserContext
from src.graph_rag.estrazione import Estrattore
from src.graph_rag.repository import Arco, Conteggio, GrafoRepository
from src.graph_rag.resolution import chiave
from src.llm.client import LLMProvider
from src.llm.embedding_client import EmbeddingClient
from src.llm.types import Message
from src.services.rag_service import contesto
from src.services.retrieval_service import RetrievalResult, RetrievalService

MARCATORE_ARCO = re.compile(r"\[arco-(\d+)\]")
MARCATORE_FONTE = re.compile(r"\[fonte-(\d+)\]")
# la forma della domanda che si conta nel database: «quante segnalazioni», e niente di più largo
QUANTE = re.compile(r"\bquante\s+segnalazioni\b", re.IGNORECASE)


class Fonte(BaseModel):
    tipo: str  # "arco", "passaggio" o "conteggio"
    document_id: str
    estratto: str


class GraphAdviceResponse(BaseModel):
    answer: str
    fonti: list[Fonte]
    entita: list[str]  # le chiavi del grafo da cui è partita la ricerca
    archi: int
    cost_eur: float


def componi_contesto(archi: list[Arco], passaggi: list[RetrievalResult]) -> str:
    """Le relazioni con la loro frase e il loro documento, poi i passaggi: due fonti etichettate."""
    relazioni = "\n".join(
        f"[arco-{i}] {a.da} -{a.tipo}-> {a.a} «{a.citazione}» (documento: {a.document_id})"
        for i, a in enumerate(archi, start=1)
    )
    return f"RELAZIONI\n{relazioni or '(nessuna)'}\n\nPASSAGGI\n{contesto(passaggi) or '(nessuno)'}"


def fonti_citate(risposta: str, archi: list[Arco], passaggi: list[RetrievalResult]) -> list[Fonte]:
    """Le fonti che la risposta cita davvero: un marcatore inventato non diventa una fonte."""
    fonti: list[Fonte] = []
    for n in dict.fromkeys(MARCATORE_ARCO.findall(risposta)):
        if 0 < int(n) <= len(archi):
            a = archi[int(n) - 1]
            fonti.append(Fonte(tipo="arco", document_id=a.document_id, estratto=a.citazione))
    for n in dict.fromkeys(MARCATORE_FONTE.findall(risposta)):
        if 0 < int(n) <= len(passaggi):
            p = passaggi[int(n) - 1]
            fonti.append(
                Fonte(tipo="passaggio", document_id=p.document_id, estratto=p.content[:200])
            )
    return fonti


def nome_leggibile(chiave_nodo: str) -> str:
    return chiave_nodo.split(":", 1)[1]


def risposta_conteggio(c: Conteggio) -> str:
    """La frase la scrive il codice: il numero viene dal database e nessuno lo riscrive."""
    chi = c.nome
    if c.totale == 0:
        # la stessa frase per «non ce ne sono» e per «non le puoi vedere»
        return f"Non risultano segnalazioni collegate a {chi}."
    codici = ", ".join(nome_leggibile(s) for s, _ in c.segnalazioni)
    altre = f", e altre {c.totale - len(c.segnalazioni)}" if c.totale > len(c.segnalazioni) else ""
    return f"Le segnalazioni collegate a {chi} sono {c.totale}: {codici}{altre} [conteggio-1]."


class GraphRagService:
    def __init__(
        self,
        grafo: GrafoRepository,
        retrieval: RetrievalService,
        embedder: EmbeddingClient,
        estrattore: Estrattore,
        llm: LLMProvider,
        prompt: str,
    ) -> None:
        self.grafo = grafo
        self.retrieval = retrieval
        self.embedder = embedder
        self.estrattore = estrattore
        self.llm = llm
        self.prompt = prompt

    async def answer(self, domanda: str, user: UserContext) -> GraphAdviceResponse:
        # 1. le entità nominate, e fra quelle quali sono nodi del grafo
        nominate, costo_domanda = await self.estrattore.nominate(domanda)
        chiavi = await self.grafo.esistenti([chiave(e) for e in nominate.entita])

        # «quante segnalazioni» su una sola entità: conta il database, filtrato per ruolo, e il
        # modello non scrive la risposta. Con due entità o nessuna si va per la strada di sempre
        if QUANTE.search(domanda):
            conteggi: list[Conteggio] = []
            for k in chiavi:
                conteggio = await self.grafo.conta_segnalazioni(k, user.role)
                if conteggio is not None:
                    conteggi.append(conteggio)
            if len(conteggi) == 1:
                return GraphAdviceResponse(
                    answer=risposta_conteggio(conteggi[0]),
                    fonti=[
                        Fonte(tipo="conteggio", document_id=documento, estratto=segnalazione)
                        for segnalazione, documento in conteggi[0].segnalazioni
                    ],
                    entita=chiavi,
                    archi=0,
                    cost_eur=float(costo_domanda),  # solo il riconoscimento: nessuna risposta
                )

        # 2 e 3. il grafo e il testo sono indipendenti: si cercano insieme. Tutti e due con i
        # livelli del ruolo: il grafo non deve far vedere ciò che il recupero nasconde
        async def passaggi_per_ruolo() -> list[RetrievalResult]:
            return await self.retrieval.search_for_user(
                await self.embedder.embed_one(domanda), user.role
            )

        archi, passaggi = await asyncio.gather(
            self.grafo.espandi(chiavi, user.role), passaggi_per_ruolo()
        )

        # 4. il contesto è l'unione, e ogni riga dice da dove viene
        risposta = await self.llm.complete(
            [
                Message(role="system", content=self.prompt),
                Message(
                    role="user",
                    content=f"{componi_contesto(archi, passaggi)}\n\nDOMANDA\n{domanda}",
                ),
            ],
            max_tokens=500,
        )
        return GraphAdviceResponse(
            answer=risposta.content,
            fonti=fonti_citate(risposta.content, archi, passaggi),
            entita=chiavi,
            archi=len(archi),
            cost_eur=float(risposta.cost_eur + costo_domanda),  # anche il riconoscimento
        )
