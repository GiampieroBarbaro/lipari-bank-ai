# src/agents/tools.py — i cinque tool, costruiti per l'operatore della richiesta
import logging
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from pydantic import BaseModel, Field

from src.agents.deps import Deps
from src.agents.registry import Tool, impronta
from src.auth.deps import UserContext
from src.db.models import Account

logger = logging.getLogger(__name__)

CONTO = "L'IBAN di un conto del cliente, come lo restituisce find_customer_accounts."
NON_DISPONIBILE = "Non risulta nel portafoglio di questo operatore."
NESSUN_MOVIMENTO = "Nessun movimento per questo conto."
NIENTE_NEI_DOCUMENTI = "Niente nei documenti visibili a questo ruolo."
SENZA_DATI = frozenset({NON_DISPONIBILE, NESSUN_MOVIMENTO, NIENTE_NEI_DOCUMENTI})

# Strada 1. La regola di sportello (data/docs/internal/paesi_rischio_elevato.md) applicata nel
# codice: il modello non confronta importi con soglie, li confronta il tool. L'elenco dei paesi
# lo tiene la Compliance: qui c'è la copia di oggi, e va aggiornata con il documento.
PAESI_RISCHIO_ELEVATO = ("venezuela", "panama")
SOGLIA_EUR = Decimal("15000")
SOGLIA_RIDOTTA_EUR = Decimal("10000")  # se nei 30 giorni prima ci sono già bonifici verso l'elenco
GIORNI_PRECEDENTI = 30


class ClienteArgs(BaseModel):
    customer_id: str = Field(
        min_length=1, description="Il codice cliente, come compare nella sua scheda."
    )


class SaldoArgs(BaseModel):
    account_id: str = Field(min_length=1, description=CONTO)


class MovimentiArgs(BaseModel):
    account_id: str = Field(min_length=1, description=CONTO)
    n: int = Field(default=5, ge=1, le=20, description="Quanti movimenti, dal più recente.")


class RicercaArgs(BaseModel):
    query: str = Field(
        min_length=3, description="La domanda in forma completa, non una parola sola."
    )


# Strada 1, seconda versione: i due tool nuovi prendono il cliente e l'etichetta del conto, come
# li dice Marco, e non l'IBAN. Con l'IBAN il modello doveva prima chiedere i conti; il 7b saltava
# quel passo e inventava l'IBAN (5 tentativi negati su 12 domande nella prima misura).
CLIENTE = "Il codice cliente, come compare nella sua scheda (per esempio C-10234)."
ETICHETTA = "L'etichetta del conto del cliente: 'principale' o 'risparmio'."


class BonificoEsteroArgs(BaseModel):
    customer_id: str = Field(min_length=1, description=CLIENTE)
    conto: str = Field(default="principale", min_length=1, max_length=32, description=ETICHETTA)
    paese: str = Field(min_length=2, max_length=60, description="Il paese del beneficiario.")
    importo: Decimal = Field(gt=0, description="L'importo del bonifico, in euro.")


class CercaMovimentiArgs(BaseModel):
    customer_id: str = Field(min_length=1, description=CLIENTE)
    conto: str = Field(default="principale", min_length=1, max_length=32, description=ETICHETTA)
    testo: str = Field(
        min_length=2,
        max_length=60,
        description="La parola da cercare nella descrizione: un paese, un esercente.",
    )
    giorni: int = Field(default=30, ge=1, le=365, description="Quanti giorni indietro.")


class SegnalazioneArgs(BaseModel):
    account_id: str = Field(min_length=1, description=CONTO)
    motivo: str = Field(
        min_length=10,
        max_length=500,
        description="Perché il caso va segnalato, in una o due frasi.",
    )
    importo: Decimal | None = Field(
        default=None, gt=0, description="L'importo dell'operazione, se c'è."
    )


def _verso_paese_a_rischio(descrizione: str) -> bool:
    testo = descrizione.casefold()
    return "bonifico" in testo and any(p in testo for p in PAESI_RISCHIO_ELEVATO)


def build_tools_for(user: UserContext, deps: Deps, *, estesi: bool = True) -> list[Tool]:
    """Costruisce i tool già legati a questo operatore. Fuori da qui l'identità non passa.

    Strada 1: con `estesi` (il default, quello dell'endpoint) i tool sono sette, e la descrizione
    del saldo rimanda a valuta_bonifico_estero. Con estesi=False restano i cinque del cancello,
    con le loro descrizioni: serve alla misura, per confrontare le due versioni.
    """

    def rifiuta(tool: str, richiesto: str) -> str:
        # il tentativo si registra: un cliente altrui chiesto cinque volte è qualcuno che prova.
        # Con l'impronta, non con il valore: cinque tentativi uguali hanno la stessa
        logger.warning(
            "tool_accesso_negato",
            extra={"tool": tool, "username": user.username, "requested": impronta(richiesto)},
        )
        return NON_DISPONIBILE

    async def conti_del_cliente(a: ClienteArgs) -> str:
        # `user` non è un parametro di questa funzione: è nella closure, e il modello
        # non ha modo di passarne un altro.
        conti = await deps.accounts.of_customer(user.username, a.customer_id)
        if not conti:
            return rifiuta("find_customer_accounts", a.customer_id)
        righe = "\n".join(f"- {c.id} ({c.label})" for c in conti)
        return f"Conti del cliente {a.customer_id}:\n{righe}"

    async def saldo(a: SaldoArgs) -> str:
        conto = await deps.accounts.of_user(user.username, a.account_id)
        if conto is None:
            return rifiuta("get_account_balance", a.account_id)
        return f"Saldo di {conto.id}: {conto.balance:.2f} EUR"

    async def movimenti(a: MovimentiArgs) -> str:
        if await deps.accounts.of_user(user.username, a.account_id) is None:
            return rifiuta("list_recent_movements", a.account_id)
        righe = await deps.movements.recent(user.username, a.account_id, limite=a.n)
        if not righe:
            return NESSUN_MOVIMENTO
        return "\n".join(f"{r.booking_date:%d/%m} {r.description} {r.amount:+.2f}" for r in righe)

    async def documenti(a: RicercaArgs) -> str:
        # il retrieval con l'ACL del ruolo: non è un tool nuovo
        passaggi = await deps.retrieval.search_for_user(
            await deps.embedder.embed_one(a.query), user.role, top_k=3
        )
        if not passaggi:
            return NIENTE_NEI_DOCUMENTI
        return "\n\n".join(f"[{r.document_id}] {r.content[:300]}" for r in passaggi)

    async def segnalazione(a: SegnalazioneArgs) -> str:
        # il solo tool che SCRIVE: il muro vale anche qui, prima di scrivere
        if await deps.accounts.of_user(user.username, a.account_id) is None:
            return rifiuta("apri_segnalazione_compliance", a.account_id)
        alert, nuova = await deps.alerts.apri(
            autore=user.username, account_id=a.account_id, motivo=a.motivo, importo=a.importo
        )
        if not nuova:
            return (
                f"La segnalazione {alert.id} su questo conto è già aperta da oggi: nessuna "
                "pratica nuova. Riferisci all'utente questo numero e non riaprirla."
            )
        return (
            f"Segnalazione {alert.id} aperta. Riferisci all'utente questo numero di pratica "
            "e che la Compliance la prenderà in carico; non riaprirla."
        )

    async def conto_del_cliente(tool: str, customer_id: str, etichetta: str) -> Account | str:
        # il muro è quello di find_customer_accounts: of_customer filtra sul portafoglio nel WHERE
        conti = await deps.accounts.of_customer(user.username, customer_id)
        if not conti:
            return rifiuta(tool, customer_id)
        scelto = next((c for c in conti if c.label.casefold() == etichetta.casefold()), None)
        if scelto is None:
            etichette = ", ".join(c.label for c in conti)
            return f"Il cliente {customer_id} non ha un conto '{etichetta}'. Conti: {etichette}."
        return scelto

    async def valuta_bonifico(a: BonificoEsteroArgs) -> str:
        conto = await conto_del_cliente("valuta_bonifico_estero", a.customer_id, a.conto)
        if isinstance(conto, str):
            return conto
        # «il Venezuela», «VENEZUELA»: il modello scrive il paese come capita
        if not any(p in a.paese.casefold() for p in PAESI_RISCHIO_ELEVATO):
            return (
                f"{a.paese} non è nell'elenco dei paesi a rischio elevato "
                "[paesi_rischio_elevato]: la regola di sportello non si applica."
            )
        dal = date.today() - timedelta(days=GIORNI_PRECEDENTI)
        precedenti = [
            m
            for m in await deps.movements.since(user.username, conto.id, dal)
            if m.amount < 0 and _verso_paese_a_rischio(m.description)
        ]
        soglia = SOGLIA_RIDOTTA_EUR if precedenti else SOGLIA_EUR
        intro = (
            f"Bonifico di {a.importo:.2f} EUR verso {a.paese} dal conto {conto.label} "
            f"({conto.id}) del cliente {a.customer_id}: paese a rischio elevato "
            f"[paesi_rischio_elevato]. Bonifici verso paesi dell'elenco negli ultimi "
            f"{GIORNI_PRECEDENTI} giorni: {len(precedenti)}. Soglia applicabile: {soglia:.0f} EUR."
        )
        if a.importo > soglia:
            return (
                f"{intro} ESITO: sopra soglia. Non si esegue allo sportello: va aperta una "
                f"segnalazione di compliance sul conto {conto.id} (apri_segnalazione_compliance). "
                "Al cliente si dice che l'operazione è in verifica, non i motivi."
            )
        return f"{intro} ESITO: sotto soglia, la regola di sportello non blocca l'operazione."

    async def cerca_movimenti(a: CercaMovimentiArgs) -> str:
        conto = await conto_del_cliente("cerca_movimenti", a.customer_id, a.conto)
        if isinstance(conto, str):
            return conto
        dal = date.today() - timedelta(days=a.giorni)
        righe = await deps.movements.since(user.username, conto.id, dal, testo=a.testo)
        if not righe:
            return NESSUN_MOVIMENTO
        return "\n".join(f"{r.booking_date:%d/%m} {r.description} {r.amount:+.2f}" for r in righe)

    cancello = [
        Tool(
            "find_customer_accounts",
            "I conti di un cliente del portafoglio, con IBAN ed etichetta. Usalo per primo "
            "quando la domanda nomina un cliente e non un IBAN; poi usa gli altri tool sul "
            "conto giusto.",
            ClienteArgs,
            conti_del_cliente,
            scrive=False,
            senza_dati=SENZA_DATI,
        ),
        Tool(
            "get_account_balance",
            "Saldo disponibile di un conto. Usalo quando la domanda riguarda quanto c'è su un "
            "conto o se basta per un'operazione. Per le operazioni già fatte usa "
            "list_recent_movements.",
            SaldoArgs,
            saldo,
            scrive=False,
            senza_dati=SENZA_DATI,
        ),
        Tool(
            "list_recent_movements",
            "Ultimi movimenti di un conto. Usalo quando la domanda riguarda operazioni già "
            "fatte: bonifici del mese, addebiti, pagamenti ricorrenti. Per la disponibilità "
            "usa get_account_balance.",
            MovimentiArgs,
            movimenti,
            scrive=False,
            senza_dati=SENZA_DATI,
        ),
        Tool(
            "search_documents",
            "Usa questo tool quando la domanda riguarda regole, soglie, procedure o adempimenti "
            "della banca. Non usarlo per dati di clienti, conti o movimenti: per quelli "
            "esistono find_customer_accounts, get_account_balance e list_recent_movements.",
            RicercaArgs,
            documenti,
            scrive=False,
            senza_dati=SENZA_DATI,
        ),
        Tool(
            "apri_segnalazione_compliance",
            "Apre una segnalazione alla Compliance su un conto del portafoglio. Usalo solo se "
            "l'utente lo chiede o se la policy recuperata la rende obbligatoria.",
            SegnalazioneArgs,
            segnalazione,
            senza_dati=SENZA_DATI,
        ),
    ]
    if not estesi:
        return cancello

    # le descrizioni dicono a cosa serve un tool e a cosa NON serve: con sette tool che si
    # somigliano, è il confine fra uno e l'altro che il modello deve leggere
    saldo_esteso = (
        "Saldo disponibile di un conto. Usalo quando la domanda riguarda quanto c'è su un conto. "
        "Per le operazioni già fatte usa list_recent_movements. Il saldo non basta a dire se un "
        "bonifico verso l'estero si può eseguire: per quello usa valuta_bonifico_estero."
    )
    return [
        replace(t, description=saldo_esteso) if t.name == "get_account_balance" else t
        for t in cancello
    ] + [
        Tool(
            "valuta_bonifico_estero",
            "Dice se un bonifico verso l'estero si può eseguire allo sportello, applicando la "
            "regola sui paesi a rischio elevato: la soglia, e i bonifici dei 30 giorni precedenti "
            "sullo stesso conto. Usalo SEMPRE prima di rispondere se un bonifico estero si può "
            "fare. Prende il codice cliente e l'etichetta del conto: non serve l'IBAN. Se "
            "l'esito chiede una segnalazione, la risposta contiene l'IBAN da passare ad "
            "apri_segnalazione_compliance.",
            BonificoEsteroArgs,
            valuta_bonifico,
            scrive=False,
            senza_dati=SENZA_DATI,
        ),
        Tool(
            "cerca_movimenti",
            "Cerca fra i movimenti di un conto di un cliente quelli la cui descrizione contiene "
            "una parola (un paese, un esercente), negli ultimi N giorni. Usalo per domande come "
            "«ha fatto bonifici verso Panama?». Prende il codice cliente e l'etichetta del conto: "
            "non serve l'IBAN. Per gli ultimi movimenti senza filtro usa list_recent_movements.",
            CercaMovimentiArgs,
            cerca_movimenti,
            scrive=False,
            senza_dati=SENZA_DATI,
        ),
    ]
