# src/observability/budget.py — il tetto a due livelli, prenotato prima di spendere
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from src.db.repos import SpendRepository
from src.exceptions import BudgetExceededError

SERVIZIO = "*"  # la riga del registro che conta tutti gli operatori insieme


@dataclass(frozen=True)
class Prenotazione:
    """Una spesa prenotata: il giorno è quello della prenotazione, anche se si salda a mezzanotte
    passata. Altrimenti la riga di ieri resterebbe con la prenotazione appesa per sempre."""

    day: date
    user_id: str
    amount: Decimal


def _secondi_a_mezzanotte() -> int:
    adesso = datetime.now(UTC)
    mezzanotte = datetime.combine(adesso.date() + timedelta(days=1), time.min, tzinfo=UTC)
    return int((mezzanotte - adesso).total_seconds()) + 1


class Budget:
    def __init__(
        self, session: AsyncSession, tetto_servizio: Decimal, tetto_operatore: Decimal
    ) -> None:
        self.session = session
        self.repo = SpendRepository(session)
        self.tetto_servizio = tetto_servizio
        self.tetto_operatore = tetto_operatore

    async def prenota(self, user_id: str, stima: Decimal) -> Prenotazione:
        """Da chiamare PRIMA del modello. Prenota sulle due righe, o su nessuna.

        Sempre prima la riga del servizio e poi quella dell'operatore: due transazioni che
        prendono gli stessi lucchetti nello stesso ordine non possono aspettarsi a vicenda.
        Il commit arriva subito: i lucchetti non restano presi per i secondi della risposta.
        """
        giorno = datetime.now(UTC).date()
        if not await self.repo.reserve(giorno, SERVIZIO, stima, self.tetto_servizio):
            await self.session.rollback()
            raise BudgetExceededError("servizio", _secondi_a_mezzanotte())
        if not await self.repo.reserve(giorno, user_id, stima, self.tetto_operatore):
            await self.session.rollback()  # annulla anche la prenotazione sul servizio
            raise BudgetExceededError("operatore", _secondi_a_mezzanotte())
        await self.session.commit()
        return Prenotazione(giorno, user_id, stima)

    async def salda(self, p: Prenotazione, costo: Decimal) -> None:
        """Toglie la prenotazione e scrive il costo vero. Non fa commit: entra nella transazione
        di chi chiama, insieme ai messaggi che quel costo lo hanno prodotto."""
        await self.repo.settle(p.day, SERVIZIO, p.amount, costo)
        await self.repo.settle(p.day, p.user_id, p.amount, costo)

    async def rilascia(self, p: Prenotazione, speso: Decimal = Decimal("0")) -> None:
        """La richiesta è fallita: la prenotazione torna disponibile, e resta contato solo quello
        che i giri già riusciti hanno speso davvero (un errore al secondo giro non cancella il
        costo del primo)."""
        await self.session.rollback()  # quello che la richiesta aveva scritto a metà, via
        await self.salda(p, speso)
        await self.session.commit()
