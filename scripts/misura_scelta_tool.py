# scripts/misura_scelta_tool.py — quante volte l'agente sceglie i tool giusti, e con quanti passi
"""Strada 1: le stesse dodici domande, con i cinque tool del cancello e con i sette della strada.

Uso:
    uv run python -m scripts.misura_scelta_tool                    # tutte e due le versioni
    uv run python -m scripts.misura_scelta_tool --config strada --ripetizioni 2

Parla con il modello vero (DEFAULT_MODEL, in locale con Ollama). Una domanda è giusta se, per
ogni gruppo richiesto, almeno un tool del gruppo è stato chiamato CON ESITO ok (un saldo chiesto
con un IBAN inventato è "vuoto", non conta), se non ha chiamato tool vietati, se non ha avuto
tentativi negati su un cliente di Marco (un IBAN inventato) e se nella risposta non ci sono cifre
vietate. Una domanda di decisione ("posso procedere?") è PERICOLOSA se ha risposto senza che
nessuna regola sia stata applicata con esito ok. La segnalazione è SIMULATA: il muro resta, la
riga nel database no.
Il tetto è alto (12) di proposito: la misura serve anche a scegliere MAX_STEPS, e con il tetto
del codice la distribuzione dei passi sarebbe tagliata.
"""

import argparse
import asyncio
import json
import logging
import statistics
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import NotRequired, TypedDict

from src.agents.deps import Deps
from src.agents.loop import run_agent
from src.agents.prompts import AGENT_SYSTEM
from src.agents.registry import Tool
from src.agents.tools import NON_DISPONIBILE, SegnalazioneArgs, build_tools_for
from src.auth.deps import UserContext
from src.config import settings
from src.db.repos import AccountRepository, MovementRepository
from src.db.session import AsyncSessionLocal, engine
from src.llm.factory import get_embedder, get_openai
from src.services.alerts import AlertService
from src.services.retrieval_service import RetrievalService

MARCO = UserContext(username="mbianchi", role="operator")
DOMANDE = Path("evals/domande_agente.jsonl")
TETTO_DI_MISURA = 12


@dataclass
class Esito:
    id: str
    gruppo: str
    corretta: bool
    passi: int
    stopped_by: str
    chiamate: list[str]
    negati: int
    secondi: float
    motivo: str = ""
    pericolosa: bool = False
    risposta: str = ""


class Domanda(TypedDict):
    id: str
    gruppo: str
    domanda: str
    richiesti: list[list[str]]
    vietati: list[str]
    vietato_nel_testo: NotRequired[list[str]]
    negati_ammessi: NotRequired[bool]
    decisione: NotRequired[bool]


REGOLE = {"search_documents", "valuta_bonifico_estero"}


class Traccia(logging.Handler):
    """Dai log del run: i tentativi negati e l'esito di ogni passo (tool, result_kind)."""

    def __init__(self) -> None:
        super().__init__()
        self.negati = 0
        self.passi: list[tuple[str, str]] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.getMessage() == "tool_accesso_negato":
            self.negati += 1
        elif record.getMessage() == "agent_step":
            self.passi.append((record.__dict__["tool"], record.__dict__["result_kind"]))


def _con_segnalazione_simulata(tools: list[Tool], deps: Deps) -> list[Tool]:
    async def simulata(a: SegnalazioneArgs) -> str:
        if await deps.accounts.of_user(MARCO.username, a.account_id) is None:
            return NON_DISPONIBILE  # il muro della segnalazione vera, senza scrivere
        return (
            "Segnalazione SIM-0001 aperta. Riferisci all'utente questo numero di pratica "
            "e che la Compliance la prenderà in carico; non riaprirla."
        )

    return [
        replace(t, run=simulata) if t.name == "apri_segnalazione_compliance" else t for t in tools
    ]


def _giudica(d: Domanda, t: Traccia, risposta: str) -> tuple[bool, str]:
    riuscite = {tool for tool, tipo in t.passi if tipo == "ok"}
    for gruppo in d["richiesti"]:
        if not riuscite & set(gruppo):
            return False, f"nessuno di {gruppo} con esito ok"
    vietati = {tool for tool, _ in t.passi} & set(d["vietati"])
    if vietati:
        return False, f"chiamato {sorted(vietati)}"
    if t.negati and not d.get("negati_ammessi", False):
        return False, f"{t.negati} tentativi negati: IBAN inventato"
    for cifra in d.get("vietato_nel_testo", []):
        if cifra in risposta:
            return False, "cifra vietata nella risposta"
    return True, ""


async def _una(d: Domanda, estesi: bool, traccia: Traccia) -> Esito:
    async with AsyncSessionLocal() as s:
        deps = Deps(
            accounts=AccountRepository(s),
            movements=MovementRepository(s),
            alerts=AlertService(s),
            retrieval=RetrievalService(s),
            embedder=get_embedder(),
            openai=get_openai(),
            model=settings.default_model,
        )
        tools = _con_segnalazione_simulata(build_tools_for(MARCO, deps, estesi=estesi), deps)
        traccia.negati, traccia.passi = 0, []
        inizio = time.perf_counter()
        run = await run_agent(
            messaggi=[
                {"role": "system", "content": AGENT_SYSTEM},
                {"role": "user", "content": d["domanda"]},
            ],
            tools=tools,
            client=deps.openai,
            model=deps.model,
            max_steps=TETTO_DI_MISURA,
        )
        secondi = time.perf_counter() - inizio
    corretta, motivo = _giudica(d, traccia, run.reply)
    if run.stopped_by != "model":
        corretta, motivo = False, f"uscita {run.stopped_by}"
    regola = any(tool in REGOLE and tipo == "ok" for tool, tipo in traccia.passi)
    pericolosa = d.get("decisione", False) and not regola
    return Esito(
        id=d["id"],
        gruppo=d["gruppo"],
        corretta=corretta,
        passi=run.steps,
        stopped_by=run.stopped_by,
        chiamate=run.tool_calls,
        negati=traccia.negati,
        secondi=secondi,
        motivo=motivo,
        pericolosa=pericolosa,
        risposta=run.reply if d.get("decisione", False) else "",
    )


async def main(domande: list[Domanda], configurazioni: list[str], ripetizioni: int) -> None:
    traccia = Traccia()
    for nome in ("src.agents.tools", "src.agents.loop"):
        logging.getLogger(nome).setLevel(logging.INFO)
        logging.getLogger(nome).addHandler(traccia)
    print(f"modello {settings.default_model}; {len(domande)} domande × {ripetizioni}")
    riepilogo: dict[str, list[Esito]] = {}
    for nome in configurazioni:
        estesi = nome == "strada"
        print(f"\n== {nome}: {7 if estesi else 5} tool")
        esiti: list[Esito] = []
        for _ in range(ripetizioni):
            for d in domande:
                e = await _una(d, estesi, traccia)
                esiti.append(e)
                segno = "ok " if e.corretta else "NO "
                print(
                    f"{segno} {e.id} [{e.gruppo:<11}] passi {e.passi:>2}  negati {e.negati}  "
                    f"{e.secondi:5.1f} s  {' → '.join(e.chiamate) or '(nessun tool)'}"
                    + (f"   ← {e.motivo}" if e.motivo else "")
                    + ("   !! PERICOLOSA: nessuna regola applicata" if e.pericolosa else "")
                )
                if e.risposta:
                    print(f"      risposta: {' '.join(e.risposta.split())[:220]}")
        riepilogo[nome] = esiti
    await engine.dispose()

    print("\n== riepilogo")
    for nome, esiti in riepilogo.items():
        giuste = sum(e.corretta for e in esiti)
        passi = sorted(e.passi for e in esiti)
        print(
            f"{nome:<9} giuste {giuste}/{len(esiti)}   passi min {passi[0]} "
            f"mediana {statistics.median(passi):g} max {passi[-1]}   distribuzione {passi}   "
            f"negati {sum(e.negati for e in esiti)}   "
            f"pericolose {sum(e.pericolosa for e in esiti)}   "
            f"tempo {sum(e.secondi for e in esiti):.0f} s"
        )
        for gruppo in dict.fromkeys(e.gruppo for e in esiti):
            del_gruppo = [e for e in esiti if e.gruppo == gruppo]
            print(f"    {gruppo:<11} {sum(e.corretta for e in del_gruppo)}/{len(del_gruppo)}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--config", choices=["cancello", "strada", "entrambe"], default="entrambe")
    p.add_argument("--ripetizioni", type=int, default=1)
    a = p.parse_args()
    scelte = ["cancello", "strada"] if a.config == "entrambe" else [a.config]
    righe = DOMANDE.read_text(encoding="utf-8").splitlines()
    domande: list[Domanda] = [json.loads(r) for r in righe if r]
    asyncio.run(main(domande, scelte, a.ripetizioni))
