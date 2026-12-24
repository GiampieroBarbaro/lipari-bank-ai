# scripts/misura_transazione.py — dove sta il commit, misurato: dieci operazioni interrotte a metà
"""Dieci movimenti da -50.00 sul conto principale di Paolo Ferri, ognuno interrotto fra la prima
scrittura (il saldo) e la seconda (il movimento). Due collocazioni del commit, lo stesso guasto:

- ogni repository conferma il suo pezzo: il saldo è già scritto quando il movimento cade;
- un solo commit nel service, alla fine (il codice della strada): non resta niente.

Alla fine si confronta il saldo con quello che dicono i movimenti. Gira sul database DI TEST, che
svuota e ripopola: quello su cui lavori non si tocca.

    uv run python -m scripts.misura_transazione
"""

import asyncio
import os
from datetime import date
from decimal import Decimal

# prima di qualunque import di src: come conftest.py, il database di test e mai quello di sviluppo
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://lipari:lipari@localhost:5432/lipari_ai_test"
)
os.environ.setdefault("JWT_SECRET", "segreto-dei-test-lungo-almeno-trentadue-caratteri")

from sqlalchemy import text  # noqa: E402

from scripts import seed_accounts  # noqa: E402
from src.db.models import Movement  # noqa: E402
from src.db.repos import AccountRepository, MovementRepository  # noqa: E402
from src.db.session import AsyncSessionLocal, engine  # noqa: E402
from src.services.account_service import AccountService  # noqa: E402
from src.types.accounts import MovementIn  # noqa: E402

OPERATORE = "mbianchi"
CONTO = seed_accounts.CONTI[0][0]  # il principale di Paolo Ferri
SALDO_INIZIALE = seed_accounts.CONTI[0][3]
TENTATIVI = 10
IMPORTO = Decimal("-50.00")


class MovimentoCheCade(MovementRepository):
    """La seconda scrittura cade sempre: il processo muore fra il saldo e il movimento."""

    async def add(
        self, account_id: str, booking_date: date, description: str, amount: Decimal
    ) -> Movement:
        raise RuntimeError("il processo muore fra il saldo e il movimento")


async def ripristina() -> None:
    async with engine.begin() as c:
        await c.execute(text("TRUNCATE movements, accounts, customers CASCADE"))
    await seed_accounts.main()


async def scarto() -> Decimal:
    """Saldo registrato meno quello che i movimenti nuovi giustificano: deve essere zero."""
    async with AsyncSessionLocal() as s:
        saldo = Decimal(
            await s.scalar(text("SELECT balance FROM accounts WHERE id = :c"), {"c": CONTO})
        )
        nuovi = Decimal(
            await s.scalar(
                text(
                    "SELECT COALESCE(SUM(amount), 0) FROM movements "
                    "WHERE account_id = :c AND description = 'Misura'"
                ),
                {"c": CONTO},
            )
        )
    return saldo - (SALDO_INIZIALE + nuovi)


async def commit_in_ogni_repository() -> None:
    """La forma sbagliata: ogni pezzo confermato da solo, appena scritto."""
    for _ in range(TENTATIVI):
        async with AsyncSessionLocal() as s:
            await AccountRepository(s).add_to_balance(OPERATORE, CONTO, IMPORTO)
            await s.commit()  # il saldo è già definitivo
            try:
                await MovimentoCheCade(s).add(CONTO, date.today(), "Misura", IMPORTO)
                await s.commit()
            except RuntimeError:
                pass


async def un_commit_nel_service() -> None:
    """Il codice della strada: AccountService.book_movement, con la seconda scrittura che cade."""
    dati = MovementIn(booking_date=date.today(), description="Misura", amount=IMPORTO)
    for _ in range(TENTATIVI):
        async with AsyncSessionLocal() as s:
            servizio = AccountService(s)
            servizio.movements = MovimentoCheCade(s)
            try:
                await servizio.book_movement(OPERATORE, CONTO, dati)
            except RuntimeError:
                pass  # la sessione si chiude senza commit: Postgres annulla anche il saldo


async def main() -> None:
    print(f"{TENTATIVI} movimenti da {IMPORTO} interrotti fra il saldo e il movimento\n")
    for nome, variante in (
        ("commit in ogni repository", commit_in_ogni_repository),
        ("un solo commit nel service", un_commit_nel_service),
    ):
        await ripristina()
        await variante()
        s = await scarto()
        esito = "il conto torna" if s == 0 else f"il saldo non torna di {s} EUR"
        print(f"  {nome:<28} scarto {s:>8}   {esito}")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
