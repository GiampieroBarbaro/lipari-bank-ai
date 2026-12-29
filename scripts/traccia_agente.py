# scripts/traccia_agente.py — una domanda all'agente, con la traccia dei passi stampata
"""Fa girare run_agent come l'endpoint, per mbianchi, e stampa le righe agent_step.

Uso: uv run python -m scripts.traccia_agente "dimmi il saldo del conto principale di C-10234"

Stampa solo quello che la riga di traccia porta già: passo, tool, tipo dell'esito, la forma
degli argomenti (lunghezza e impronta, mai il valore). Nessun saldo, nessun IBAN.
"""

import asyncio
import logging
import sys

from src.agents.deps import Deps
from src.agents.loop import run_agent
from src.agents.prompts import AGENT_SYSTEM
from src.agents.tools import build_tools_for
from src.auth.deps import UserContext
from src.config import settings
from src.db.repos import AccountRepository, MovementRepository
from src.db.session import AsyncSessionLocal, engine
from src.llm.factory import get_embedder, get_openai
from src.services.alerts import AlertService
from src.services.retrieval_service import RetrievalService

MARCO = UserContext(username="mbianchi", role="operator")


class Traccia(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        d = record.__dict__
        if record.getMessage() == "agent_step":
            print(
                f"  passo {d['step']}: {d['tool']:<30} {d['result_kind']:<7} "
                f"argomenti={d['tool_args']} {d['duration_ms']} ms"
            )
        elif record.getMessage() in ("tool_accesso_negato", "tool_inesistente", "tool_fallito"):
            print(f"  !! {record.getMessage()} ({d.get('tool')})")


async def main(domanda: str) -> None:
    handler = Traccia()
    for nome in ("src.agents.loop", "src.agents.tools"):
        log = logging.getLogger(nome)
        log.setLevel(logging.INFO)
        log.addHandler(handler)
    async with AsyncSessionLocal() as s:
        conti = await AccountRepository(s).ids_in_portfolio(MARCO.username)
        print(f"modello {settings.default_model}; conti nel portafoglio di Marco: {len(conti)}")
        deps = Deps(
            accounts=AccountRepository(s),
            movements=MovementRepository(s),
            alerts=AlertService(s),
            retrieval=RetrievalService(s),
            embedder=get_embedder(),
            openai=get_openai(),
            model=settings.default_model,
        )
        run = await run_agent(
            messaggi=[
                {"role": "system", "content": AGENT_SYSTEM},
                {"role": "user", "content": domanda},
            ],
            tools=build_tools_for(MARCO, deps),
            client=deps.openai,
            model=deps.model,
        )
    await engine.dispose()
    print(f"stopped_by={run.stopped_by} steps={run.steps} chiamate={len(run.tool_calls)}")
    print(f"risposta: {run.reply}")


if __name__ == "__main__":
    asyncio.run(
        main(" ".join(sys.argv[1:]) or "dimmi il saldo del conto principale del cliente C-10234")
    )
