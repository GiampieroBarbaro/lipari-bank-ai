# scripts/entita_domanda.py — da dove parte il grafo: le entità che qwen riconosce in ogni domanda
"""Per ogni caso del dataset stampa le entità riconosciute, le loro chiavi, quali sono nodi del
grafo e, per le domande «quante segnalazioni», il conteggio del database per ruolo.
Spiega i casi con «0 archi» del confronto: se nessuna chiave è un nodo, il grafo non parte.

uv run python -m scripts.entita_domanda
uv run python -m scripts.entita_domanda --dataset evals/datasets/grafo_generato.jsonl
"""

import argparse
import asyncio
import json
from pathlib import Path

from src.api.graph import get_estrattore
from src.db.session import AsyncSessionLocal, engine
from src.graph_rag.repository import GrafoRepository
from src.graph_rag.resolution import chiave
from src.graph_rag.service import QUANTE
from src.llm.factory import get_instructor


async def main(domande: list[tuple[str, str]]) -> None:
    estrattore = get_estrattore(get_instructor())
    async with AsyncSessionLocal() as s:
        grafo = GrafoRepository(s)
        for id_, domanda in domande:
            nominate, _ = await estrattore.nominate(domanda)
            chiavi = [chiave(e) for e in nominate.entita]
            nodi = await grafo.esistenti(chiavi)
            print(f"{id_:22} {domanda}")
            for e, k in zip(nominate.entita, chiavi, strict=True):
                print(f"{'':22}   {e.tipo:12} {e.menzione!r:32} -> {k}")
            print(f"{'':22}   nodi del grafo: {nodi or 'nessuno: il grafo non parte'}")
            if QUANTE.search(domanda):
                for ruolo in ("compliance_lead", "operator"):
                    for k in nodi:
                        c = await grafo.conta_segnalazioni(k, ruolo)
                        if c is not None:
                            print(f"{'':22}   conteggio {ruolo:16} {k}: {c.totale}")
    await engine.dispose()


if __name__ == "__main__":
    argomenti = argparse.ArgumentParser()
    argomenti.add_argument("--dataset", type=Path, default=Path("evals/datasets/grafo.jsonl"))
    a = argomenti.parse_args()
    righe = [json.loads(r) for r in a.dataset.read_text(encoding="utf-8").splitlines() if r.strip()]
    asyncio.run(main([(r["id"], r["domanda"]) for r in righe]))
