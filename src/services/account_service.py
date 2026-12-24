# src/services/account_service.py — i conti del portafoglio: i movimenti e la spesa di un periodo
import datetime as dt
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from src.db.repos import AccountRepository, MovementRepository
from src.exceptions import AccountNotFoundError, InvalidPeriodError
from src.types.accounts import (
    MonthlySpending,
    MovementBooked,
    MovementIn,
    MovementOut,
    Spending,
)


class AccountService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session  # strada 2: il service chiude la transazione, i repository no
        self.accounts = AccountRepository(session)
        self.movements = MovementRepository(session)

    async def _verifica(self, username: str, account_id: str, dal: dt.date, al: dt.date) -> None:
        if dal > al:
            raise InvalidPeriodError()
        if await self.accounts.of_user(username, account_id) is None:
            raise AccountNotFoundError(account_id)

    async def movements_with_owner(
        self, username: str, account_id: str, dal: dt.date, al: dt.date
    ) -> list[MovementOut]:
        await self._verifica(username, account_id, dal, al)
        righe = await self.movements.with_owner(username, account_id, dal, al)
        return [
            MovementOut(
                booking_date=m.booking_date,
                description=m.description,
                amount=m.amount,
                owner=intestatario,
            )
            for m, intestatario in righe
        ]

    async def spending(self, username: str, account_id: str, dal: dt.date, al: dt.date) -> Spending:
        await self._verifica(username, account_id, dal, al)
        mesi = await self.movements.spent_by_month(username, account_id, dal, al)
        return Spending(
            account_id=account_id,
            date_from=dal,
            date_to=al,
            months=[MonthlySpending(month=m, spent=s) for m, s in mesi],
            total=sum((s for _, s in mesi), Decimal("0")),  # Decimal su Decimal: al centesimo
        )

    async def book_movement(
        self, username: str, account_id: str, dati: MovementIn
    ) -> MovementBooked:
        """Strada 2: il movimento e il saldo, nella stessa transazione. O tutti e due, o niente.

        Le due scritture non confermano niente da sole. Se la seconda fallisce, o se cade il
        processo prima del commit, la sessione si chiude senza commit e Postgres annulla anche
        la prima: il saldo resta quello di prima, e nessun movimento resta senza il suo saldo.
        """
        # 1. il saldo: un UPDATE atomico, filtrato per portafoglio. Un conto che non è
        #    dell'operatore non viene toccato, e risponde come un conto che non esiste
        saldo = await self.accounts.add_to_balance(username, account_id, dati.amount)
        if saldo is None:
            raise AccountNotFoundError(account_id)
        # 2. il movimento, che spiega perché il saldo è cambiato
        movimento = await self.movements.add(
            account_id, dati.booking_date, dati.description, dati.amount
        )
        # 3. una volta sola, alla fine: chi legge il service vede dove il lavoro finisce
        await self.session.commit()
        return MovementBooked(
            movement_id=movimento.id,
            account_id=account_id,
            booking_date=movimento.booking_date,
            description=movimento.description,
            amount=movimento.amount,
            balance=saldo,
        )
