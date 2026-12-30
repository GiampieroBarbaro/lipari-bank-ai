# src/config.py — la configurazione: se manca qualcosa, il progetto non parte e dice cosa
import re
import sys
from decimal import Decimal
from typing import Literal

from pydantic import Field, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict, SettingsError


class Settings(BaseSettings):
    """La configurazione del progetto, letta dall'ambiente e dal file `.env`."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "LipariBank AI"
    environment: Literal["development", "test", "production"] = "development"
    debug: bool = False

    # obbligatorie, e non vuote: una riga «DATABASE_URL=» nel .env non basta a far partire.
    # La description è quella che legge chi avvia, quando la variabile manca.
    database_url: str = Field(
        min_length=1,
        description="la stringa di connessione, postgresql+asyncpg://utente:password@host:5432/nome",
    )
    jwt_secret: str = Field(
        min_length=32,  # HS256 vuole una chiave di almeno 256 bit
        description="un segreto di almeno 32 caratteri: "
        'uv run python -c "import secrets; print(secrets.token_urlsafe(48))"',
    )

    # facoltative all'avvio: servono quando si chiama un modello, e la sonda dice se ci sono
    openai_api_key: str = ""
    anthropic_api_key: str = ""

    default_model: str = "gpt-4o-mini"
    embedding_model: str = "text-embedding-3-small"
    max_tokens_per_request: int = 2000
    cors_origins: list[str] = ["http://localhost:5173"]
    daily_budget_eur: Decimal = Decimal("5.00")  # il tetto di spesa del modello, al giorno
    soglia_approvazione_eur: Decimal = Decimal("5000")  # sopra, decide una persona
    # vuoto: le API di OpenAI. Un indirizzo compatibile, come Ollama in locale
    # (http://localhost:11434/v1), sostituisce OpenAI per la chat e per gli embedding
    llm_base_url: str = ""
    llm_timeout_s: float = 20.0  # un modello locale su CPU può chiedere un minuto
    # la riscrittura solo per le domande corte, al massimo tante parole: 0 vuol dire sempre.
    # 5 viene dal dataset: le 9 domande informali hanno da 2 a 4 parole, le altre 21 almeno 6
    rewrite_max_parole: int = 5
    # i passaggi che l'advisor dà al modello: ognuno costa circa 150 token da leggere, cioè
    # 2,5 secondi su CPU. Il runner degli eval misura con lo stesso numero (evals/runner.py, K)
    advice_top_k: int = 3
    # vuota vuol dire «niente Redis»: le cache restano nel processo, come in sviluppo
    redis_url: str = ""

    @field_validator("jwt_secret")
    @classmethod
    def _non_il_segnaposto(cls, v: str) -> str:
        # il valore d'esempio è lungo abbastanza, ma è scritto nel repository
        if v.startswith("cambiami"):
            raise ValueError("è il valore d'esempio di .env.example, generane uno tuo")
        return v


# La dimensione dei vettori è dello schema, non dell'ambiente: cambiarla vuol dire una migration
# e ricalcolare l'indice. 1024 è quella di bge-m3 (Ollama) e di voyage-4; a OpenAI si chiede
# text-embedding-3-small con dimensions=1024.
EMBEDDING_DIM = 1024


def spiega(errore: ValidationError) -> str:
    """Da un errore di validazione al messaggio per chi avvia: quale variabile, cosa ci va, dove."""
    righe = ["Configurazione non valida: il progetto non parte."]
    for e in errore.errors():
        campo = str(e["loc"][0])
        info = Settings.model_fields.get(campo)
        stato = "manca" if e["type"] == "missing" else f"valore non valido ({e['msg']})"
        cosa = f" Ci va {info.description}." if info and info.description else ""
        righe.append(f"  - {campo.upper()}: {stato}.{cosa}")
    righe.append("Si scrive nel file .env (l'elenco completo sta in .env.example) o nell'ambiente.")
    return "\n".join(righe)


def carica() -> Settings:
    try:
        return Settings()
    except ValidationError as e:
        # SystemExit con un testo: il messaggio va su stderr e il processo esce con codice 1,
        # senza un traceback che parla d'altro
        sys.exit(spiega(e))
    except SettingsError as e:
        # un valore che non si riesce nemmeno a leggere, come una lista scritta senza JSON
        trovato = re.search(r'field "(\w+)"', str(e))
        nome = trovato.group(1).upper() if trovato else "una variabile"
        sys.exit(
            "Configurazione non valida: il progetto non parte.\n"
            f"  - {nome}: valore non leggibile. Una lista si scrive in JSON, per esempio "
            '["http://localhost:5173"].'
        )


settings = carica()  # qui, in avvio: se manca qualcosa, il processo si ferma e dice cosa
