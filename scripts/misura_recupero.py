# scripts/misura_recupero.py — la linea di partenza: il documento giusto è fra i primi cinque?
"""Per ogni domanda di evals/domande_recupero.jsonl cerca i passaggi con l'embedder configurato e
dice in che posizione arriva il documento atteso, con la soglia e senza. Con --riscrittore la
domanda passa prima dal QueryRewriter, come nell'advisor: la differenza fra le due misure è
quanto la riscrittura aiuta (o toglie) al recupero.

    uv run python -m scripts.misura_recupero                     # la domanda com'è
    uv run python -m scripts.misura_recupero --riscrittore       # riscritta, come in /advice
    uv run python -m scripts.misura_recupero --ruolo operator    # il recupero filtrato per ruolo

Il ruolo predefinito è admin, che vede tutti i livelli: si misura il recupero, non i permessi.
Gira sul database di sviluppo, dopo `scripts/ingest_docs.py`.
"""

import argparse
import asyncio
import json
from pathlib import Path

from src.config import settings
from src.db.session import AsyncSessionLocal, engine
from src.llm.factory import get_embedder, get_llm_provider
from src.llm.prompt import load_prompt
from src.llm.rewriter import QueryRewriter
from src.services.retrieval_service import SOGLIA_PREDEFINITA, RetrievalService

DOMANDE = Path("evals/domande_recupero.jsonl")


def posizione(documenti: list[str], atteso: str) -> int | None:
    """La posizione, da 1, del primo passaggio del documento atteso; None se non c'è."""
    return next((i for i, d in enumerate(documenti, start=1) if d == atteso), None)


async def main(
    casi: list[dict[str, str]], k: int, soglia: float, riscrivi: bool, ruolo: str
) -> None:
    embedder = get_embedder()
    riscrittore = QueryRewriter(get_llm_provider(), load_prompt("rewrite_system_v1"), riscrivi)
    trovati_soglia = trovati_tutti = primi = 0
    per_tipo: dict[str, list[int]] = {}
    print(
        f"embedding: {settings.embedding_model}  riscrittore: {'sì' if riscrivi else 'no'}  "
        f"ruolo: {ruolo}  k={k}  soglia={soglia}\n"
    )
    print(f"{'caso':5} {'tipo':7} {'con soglia':>11} {'senza':>6} {'sim. max':>9}  cercato")
    async with AsyncSessionLocal() as s:
        recupero = RetrievalService(s)
        for c in casi:
            cercata = await riscrittore.rewrite(c["domanda"])
            vettore = await embedder.embed_one(cercata)
            con = await recupero.search_for_user(vettore, ruolo, top_k=k, soglia=soglia)
            senza = await recupero.search_for_user(vettore, ruolo, top_k=k, soglia=-1.0)
            p_con = posizione([p.document_id for p in con], c["documento"])
            p_senza = posizione([p.document_id for p in senza], c["documento"])
            trovati_soglia += p_con is not None
            trovati_tutti += p_senza is not None
            primi += p_con == 1
            per_tipo.setdefault(c["tipo"], []).append(int(p_con is not None))
            massima = senza[0].similarity if senza else 0.0
            print(
                f"{c['id']:5} {c['tipo']:7} {p_con or '-':>11} {p_senza or '-':>6} "
                f"{massima:>9.3f}  {cercata[:70]}"
            )
    await engine.dispose()
    n = len(casi)
    print(f"\nnei primi {k}, con la soglia: {trovati_soglia}/{n}   senza: {trovati_tutti}/{n}")
    print(f"in prima posizione, con la soglia: {primi}/{n}")
    for tipo, esiti in sorted(per_tipo.items()):
        print(f"  {tipo}: {sum(esiti)}/{len(esiti)}")


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--k", type=int, default=5)
    a.add_argument("--soglia", type=float, default=SOGLIA_PREDEFINITA)
    a.add_argument("--riscrittore", action="store_true")
    a.add_argument("--ruolo", default="admin")
    argomenti = a.parse_args()
    righe = DOMANDE.read_text(encoding="utf-8").splitlines()  # il file si legge fuori dal loop
    casi = [json.loads(r) for r in righe if r.strip()]
    asyncio.run(main(casi, argomenti.k, argomenti.soglia, argomenti.riscrittore, argomenti.ruolo))
