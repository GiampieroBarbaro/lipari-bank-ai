# src/config.py — la configurazione: se manca qualcosa, il progetto non parte e dice cosa
import ipaddress
import sys
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, ValidationError, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.sviluppo import SEGRETI_DI_SVILUPPO


def _in_produzione(info: ValidationInfo) -> bool:
    # environment è dichiarato prima dei campi controllati, quindi è già validato qui
    return info.data.get("environment") == "production"


def _host_locale(host: str | None) -> bool:
    """localhost, un loopback (127.x, ::1), 0.0.0.0, o nessun host: va bene solo in sviluppo."""
    if not host or host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        indirizzo = ipaddress.ip_address(host)
    except ValueError:
        return False  # un nome, non un indirizzo
    return indirizzo.is_loopback or indirizzo.is_unspecified


class Settings(BaseSettings):
    """La configurazione del progetto, letta dall'ambiente e dal file `.env`."""

    # hide_input_in_errors: un errore su JWT_SECRET o DATABASE_URL non riporta il valore letto
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )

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

    # --- regole che valgono solo con ENVIRONMENT=production -----------------------------------
    # Sono validatori di campo, non di modello: l'errore porta il nome della variabile, e
    # spiega() lo mostra come gli altri. Falliscono tutti insieme, in un solo avvio.

    @field_validator("debug")
    @classmethod
    def _debug_spento_in_produzione(cls, valore: bool, info: ValidationInfo) -> bool:
        if valore and _in_produzione(info):
            raise ValueError("in produzione DEBUG deve essere false")
        return valore

    @field_validator("database_url")
    @classmethod
    def _database_non_locale_in_produzione(cls, valore: str, info: ValidationInfo) -> str:
        host = urlsplit(valore).hostname
        if _in_produzione(info) and _host_locale(host):
            # l'host sì, la stringa no: contiene la password del database
            raise ValueError(f"in produzione il database non può stare su {host or 'host vuoto'}")
        return valore

    @field_validator("jwt_secret")
    @classmethod
    def _segreto_vero_in_produzione(cls, valore: str, info: ValidationInfo) -> str:
        if _in_produzione(info) and valore in SEGRETI_DI_SVILUPPO:
            raise ValueError("in produzione JWT_SECRET non può essere il segreto dei test")
        return valore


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


settings = carica()  # qui, in avvio: se manca qualcosa, il processo si ferma e dice cosa
