# src/api/movements.py — l'estratto dei movimenti, caricato in blocco
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Response, UploadFile

from src.services.import_registry import RegistroImport, get_registro
from src.types.error import ErrorResponse
from src.types.movements import ImportResult

router = APIRouter(prefix="/api/ai", tags=["Movements"])

# Gli esempi che /docs mostra per ogni risposta: chi userà l'API li legge prima di leggere te.
# Sono documentazione, non comportamento: le risposte vere le producono il servizio e gli handler.
ESEMPI: dict[int | str, dict[str, object]] = {
    200: {
        "description": "Righe importate e righe scartate, ognuna con il suo numero nel file",
        "content": {
            "application/json": {
                "example": {
                    "imported_count": 193,
                    "problems": [
                        {"row": 2, "reason": "amount: Input should be greater than 0"},
                        {"row": 45, "reason": "date: Value error, la data va scritta AAAA-MM-GG"},
                    ],
                }
            }
        },
    },
    409: {
        "model": ErrorResponse,
        "description": "La stessa Idempotency-Key è già stata usata per un file diverso",
        "content": {
            "application/json": {
                "example": {
                    "timestamp": "2026-12-22T13:24:51Z",
                    "status": 409,
                    "error": "IDEMPOTENCY_CONFLICT",
                    "message": "Questa Idempotency-Key è già stata usata per un file diverso: "
                    "usane una nuova",
                    "path": "/api/ai/movements/import",
                    "details": None,
                }
            }
        },
    },
    422: {
        "model": ErrorResponse,
        "description": "File vuoto, non CSV o con l'intestazione sbagliata; oppure file mancante",
        "content": {
            "application/json": {
                "example": {
                    "timestamp": "2026-12-22T13:15:27Z",
                    "status": 422,
                    "error": "INVALID_FILE",
                    "message": "Il file è vuoto",
                    "path": "/api/ai/movements/import",
                    "details": None,
                }
            }
        },
    },
}


@router.post(
    "/movements/import",
    response_model=ImportResult,
    summary="Importa un CSV di movimenti",
    description=(
        "Importa le righe valide e rende conto, per numero di riga, di ognuna scartata. "
        "Lo stesso file caricato di nuovo (stessa Idempotency-Key, o stesso contenuto) non "
        "importa niente: restituisce l'esito della prima volta con Idempotent-Replayed: true."
    ),
    responses=ESEMPI,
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
