# src/types/accounts.py — i movimenti di un conto, e la spesa per mese
import datetime as dt
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class MovementOut(BaseModel):
    booking_date: dt.date
    description: str
    amount: Decimal  # nel JSON esce come stringa, "-87.40": un importo non passa da un float
    owner: str  # l'intestatario del conto, dalla JOIN


class MonthlySpending(BaseModel):
    month: str  # "2026-07"
    spent: Decimal


class Spending(BaseModel):
    account_id: str
    date_from: dt.date
    date_to: dt.date
    months: list[MonthlySpending]
    total: Decimal


# ---- strada 2: un movimento nuovo, che aggiorna anche il saldo


class MovementIn(BaseModel):
    """Il movimento da registrare. Il conto arriva dal percorso, l'operatore dal server."""

    model_config = ConfigDict(str_strip_whitespace=True)

    booking_date: dt.date
    description: str = Field(min_length=1, max_length=200)
    # decimal_places=2: «12.345» si rifiuta qui. La colonna Numeric(12, 2) lo arrotonderebbe in
    # silenzio a 12.35, e il movimento registrato non sarebbe quello che il chiamante ha mandato
    amount: Decimal = Field(max_digits=12, decimal_places=2, description="Negativo = uscita")

    @field_validator("amount")
    @classmethod
    def non_zero(cls, v: Decimal) -> Decimal:
        if v == 0:
            raise ValueError("un movimento da zero non è un movimento")
        return v


class MovementBooked(BaseModel):
    movement_id: str
    account_id: str
    booking_date: dt.date
    description: str
    amount: Decimal
    balance: Decimal  # il saldo dopo il movimento, letto dalla stessa transazione
