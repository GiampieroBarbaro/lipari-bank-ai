# src/api/movements.py — l'estratto dei movimenti, caricato in blocco
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Response, UploadFile

from src.services.import_registry import RegistroImport, get_registro
from src.types.error import ErrorResponse
from src.types.movements import ImportResult

router = APIRouter(prefix="/api/ai", tags=["Movements"])


@router.post(
    "/movements/import",
    response_model=ImportResult,
    summary="Importa un CSV di movimenti",
    description=(
        "Importa le righe valide e rende conto, per numero di riga, di ognuna scartata. "
        "Lo stesso file caricato di nuovo (stessa Idempotency-Key, o stesso contenuto) non "
        "importa niente: restituisce l'esito della prima volta con Idempotent-Replayed: true."
    ),
    responses={409: {"model": ErrorResponse, "description": "Idempotency-Key già usata"}},
)
async def import_movements(
    file: UploadFile,
    response: Response,
    registro: Annotated[RegistroImport, Depends(get_registro)],
    idempotency_key: Annotated[
        str | None,
        Header(
            pattern=r"^[A-Za-z0-9-]{8,64}$",
            description="Un identificativo del caricamento, scelto dal chiamante",
        ),
    ] = None,
) -> ImportResult:
    esito = registro.importa(await file.read(), idempotency_key)
    if esito.ripetuto:
        # un'intestazione, non un campo: il corpo resta il contratto di prima, identico
        response.headers["Idempotent-Replayed"] = "true"
    return esito.risultato
