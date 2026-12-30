# tests/test_g10_leva.py — la riscrittura condizionale: le domande informali si riscrivono ancora
import json
from pathlib import Path

from evals import runner
from src.config import settings
from src.llm.rewriter import QueryRewriter
from tests.finti import ModelloFisso

CASI = [
    json.loads(r)
    for r in Path("evals/datasets/advice.jsonl").read_text(encoding="utf-8").splitlines()
    if r.strip()
]


async def test_le_domande_informali_del_dataset_vengono_riscritte() -> None:
    """La proprietà della leva: la regola salta le domande scritte per intero, non quelle corte.

    È la trappola della leva 1: le domande da saltare per risparmiare sono proprio quelle che
    hanno bisogno della riscrittura. Qui si prende ogni caso «informale» del dataset vero.
    """
    # i casi segnati «informale», più i refusi e «ven ok?», che il G6 ha reso il caso tipico
    # una volta ciascuna: «ven ok?» c'è due volte (Giulia e Marco), e la seconda è dalla cache
    informali = list(
        dict.fromkeys(
            c["input"]["question"]
            for c in CASI
            if "informale" in c.get("nota", "")
            or "battitura" in c.get("nota", "")
            or c["input"]["question"] == "ven ok?"
        )
    )
    assert len(informali) >= 6  # il test non deve passare perché i casi sono spariti
    modello = ModelloFisso("una domanda riscritta per il recupero")
    r = QueryRewriter(modello, "P", max_parole=settings.rewrite_max_parole or None)
    for domanda in informali:
        esito = await r.riscrivi_per_ricerca(domanda)
        assert not esito.saltata and esito.testo != domanda, domanda
    assert len(modello.ricevuti) == len(informali)  # una chiamata al modello per ognuna

    # e una domanda scritta per intero non chiama il modello: è da lì che viene il tempo
    lunga = "Quali commissioni pago per un bonifico extra-SEPA e quanto ci mette ad arrivare?"
    esito = await r.riscrivi_per_ricerca(lunga)
    assert esito.saltata and esito.testo == lunga and esito.cost_eur == 0
    assert len(modello.ricevuti) == len(informali)


def test_il_runner_misura_con_lo_stesso_k_della_produzione() -> None:
    """La trappola della leva 4: con meno passaggi in produzione, il recall va misurato a quel K.

    Un runner rimasto a 5 misurerebbe un sistema che non c'è più.
    """
    assert runner.K == settings.advice_top_k
