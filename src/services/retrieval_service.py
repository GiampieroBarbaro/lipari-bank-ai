# src/services/retrieval_service.py — la ricerca sui passaggi: per vicinanza, e per codici esatti
import re

from pydantic import BaseModel
from sqlalchemy import text as sql
from sqlalchemy.ext.asyncio import AsyncSession

SOGLIA_PREDEFINITA = 0.35  # da tarare sui propri documenti: non è un numero universale

# Strada 2. Un codice di procedura o di modulo (PRC-2047, AML-07, SOS-3) non somiglia a niente
# per un embedding: la sua vicinanza resta bassa anche nel passaggio che lo contiene. Le parole
# esatte lo trovano. La ricerca per parole parte solo per questi identificativi: con tutte le
# parole della domanda, «tasso» o «conto» porterebbero passaggi per ogni domanda, anche fuori
# dai documenti, e il rifiuto senza modello smetterebbe di funzionare.
CODICE = re.compile(r"\b[A-Za-z]{2,5}-\d{1,5}\b")
CANDIDATI = 20  # quanti passaggi per lista entrano nella fusione
RRF_K = 60  # la costante della Reciprocal Rank Fusion: smorza il peso dei primi posti


class RetrievalResult(BaseModel):
    chunk_id: str
    document_id: str
    content: str
    similarity: float
    trovato_per: str = "vettore"  # "vettore", "parole" o "entrambi": da dove viene il passaggio


def codici(domanda: str) -> list[str]:
    """Gli identificativi che la domanda scrive, ciascuno una volta, nell'ordine."""
    return list(dict.fromkeys(m.group(0).upper() for m in CODICE.finditer(domanda)))


def fondi(
    per_vettore: list[RetrievalResult],
    per_parole: list[RetrievalResult],
    top_k: int,
    soglia: float,
) -> list[RetrievalResult]:
    """La Reciprocal Rank Fusion: ogni lista dà 1 / (RRF_K + posizione), e si somma.

    Le similarità del coseno (0..1) e i punteggi di ts_rank (senza un massimo) sono su scale
    diverse: sommarli vorrebbe dire scegliere un peso a caso. Le posizioni si confrontano.
    Un passaggio resta se supera la soglia di vicinanza, o se contiene il codice cercato: il
    codice esatto è una prova che la vicinanza non vede.
    """
    punti: dict[str, float] = {}
    passaggi: dict[str, RetrievalResult] = {}
    for lista, origine in ((per_vettore, "vettore"), (per_parole, "parole")):
        for posizione, p in enumerate(lista, start=1):
            punti[p.chunk_id] = punti.get(p.chunk_id, 0.0) + 1 / (RRF_K + posizione)
            if p.chunk_id in passaggi and passaggi[p.chunk_id].trovato_per != origine:
                passaggi[p.chunk_id] = passaggi[p.chunk_id].model_copy(
                    update={"trovato_per": "entrambi"}
                )
            elif p.chunk_id not in passaggi:
                passaggi[p.chunk_id] = p.model_copy(update={"trovato_per": origine})
    tenuti = [p for p in passaggi.values() if p.trovato_per != "vettore" or p.similarity >= soglia]
    return sorted(tenuti, key=lambda p: -punti[p.chunk_id])[:top_k]


class RetrievalService:
    """La ricerca sui passaggi dei documenti."""

    SQL = sql(
        """
        SELECT id, document_id, content,
               1 - (embedding <=> CAST(:q AS vector)) AS similarity
        FROM document_chunks
        WHERE 1 - (embedding <=> CAST(:q AS vector)) >= :soglia
        ORDER BY embedding <=> CAST(:q AS vector)
        LIMIT :k
        """
    )

    # Ogni codice diventa la sua tsquery: Postgres spezza PRC-2047 in 'prc' & '-2047', e
    # plainto_tsquery fa lo stesso con la domanda, quindi si trovano. Più codici: basta uno.
    SQL_PAROLE = sql(
        """
        SELECT id, document_id, content,
               1 - (embedding <=> CAST(:q AS vector)) AS similarity
        FROM document_chunks, unnest(CAST(:codici AS text[])) AS c(codice)
        WHERE ricerca @@ plainto_tsquery('simple', c.codice)
        GROUP BY document_chunks.id
        ORDER BY count(*) DESC,
                 max(ts_rank_cd(ricerca, plainto_tsquery('simple', c.codice))) DESC
        LIMIT :k
        """
    )

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def search(
        self, query_vec: list[float], top_k: int = 5, soglia: float = SOGLIA_PREDEFINITA
    ) -> list[RetrievalResult]:
        """I passaggi più vicini al vettore della domanda, dal più vicino.

        Prende il **vettore**, non la domanda: vettorizzare è compito di chi chiama, e
        così la stessa ricerca serve chiunque abbia già il vettore, senza pagare un
        embedding che qualcuno ha già fatto.

        Sotto la soglia non torna niente: una lista vuota è una risposta, e il chiamante
        deve poterla distinguere da cinque passaggi irrilevanti.
        """
        righe = await self.session.execute(
            self.SQL, {"q": str(query_vec), "k": top_k, "soglia": soglia}
        )
        return [
            RetrievalResult(
                chunk_id=str(r.id),
                document_id=r.document_id,
                content=r.content,
                similarity=float(r.similarity),
            )
            for r in righe
        ]

    async def per_codici(self, query_vec: list[float], cercati: list[str]) -> list[RetrievalResult]:
        """I passaggi che contengono almeno uno dei codici, prima quelli che ne hanno di più."""
        if not cercati:
            return []
        righe = await self.session.execute(
            self.SQL_PAROLE, {"q": str(query_vec), "codici": cercati, "k": CANDIDATI}
        )
        return [
            RetrievalResult(
                chunk_id=str(r.id),
                document_id=r.document_id,
                content=r.content,
                similarity=float(r.similarity),
                trovato_per="parole",
            )
            for r in righe
        ]

    async def search_ibrida(
        self,
        domanda: str,
        query_vec: list[float],
        top_k: int = 5,
        soglia: float = SOGLIA_PREDEFINITA,
    ) -> list[RetrievalResult]:
        """Vicinanza e codici esatti, fusi per posizione. Senza codici è la ricerca di prima."""
        cercati = codici(domanda)
        if not cercati:
            return await self.search(query_vec, top_k, soglia)
        per_vettore = await self.search(query_vec, CANDIDATI, soglia=-1.0)
        per_parole = await self.per_codici(query_vec, cercati)
        return fondi(per_vettore, per_parole, top_k, soglia)
