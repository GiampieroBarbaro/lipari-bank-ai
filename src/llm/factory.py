# src/llm/factory.py — un solo posto decide quale fornitore, e con quali client
from functools import cache

import instructor
from anthropic import AsyncAnthropic
from openai import AsyncOpenAI

from src.cache import get_redis
from src.config import EMBEDDING_DIM, settings
from src.exceptions import AppError
from src.llm.anthropic_provider import AnthropicProvider
from src.llm.client import LLMProvider
from src.llm.embedding_client import EmbeddingClient
from src.llm.embeddings import CachedEmbedder
from src.llm.openai_provider import OpenAIProvider


def _chiave(valore: str, nome: str) -> str:
    if not valore:  # l'SDK rifiuta una chiave vuota: meglio un errore che dica quale manca
        raise AppError(503, "LLM_NOT_CONFIGURED", f"Manca {nome}: il modello non è configurato")
    return valore


def _locale() -> bool:
    """Un indirizzo compatibile al posto di OpenAI: Ollama, in locale, senza chiave."""
    return bool(settings.llm_base_url)


@cache  # un client per processo: tiene il suo pool di connessioni
def _openai() -> AsyncOpenAI:
    # timeout scelto, non ereditato (il default è di dieci minuti); max_retries è quello dell'SDK
    if _locale():
        # Ollama non controlla la chiave, ma l'SDK ne vuole una non vuota
        return AsyncOpenAI(
            base_url=settings.llm_base_url,
            api_key="ollama",
            timeout=settings.llm_timeout_s,
            max_retries=2,
        )
    return AsyncOpenAI(
        api_key=_chiave(settings.openai_api_key, "OPENAI_API_KEY"),
        timeout=settings.llm_timeout_s,
        max_retries=2,
    )


@cache
def _anthropic() -> AsyncAnthropic:
    return AsyncAnthropic(
        api_key=_chiave(settings.anthropic_api_key, "ANTHROPIC_API_KEY"),
        timeout=20.0,
        max_retries=2,
    )


def get_llm_provider() -> LLMProvider:
    modello = settings.default_model
    if _locale() or modello.startswith("gpt"):  # in locale, il modello è quello di Ollama
        return OpenAIProvider(_openai(), modello)
    if modello.startswith("claude"):
        return AnthropicProvider(_anthropic(), modello)
    raise ValueError(f"Modello sconosciuto: {modello}")


def get_openai() -> AsyncOpenAI:
    """Il client dell'SDK, per chi deve parlarci direttamente: lo stesso, con lo stesso timeout."""
    return _openai()


@cache
def get_instructor() -> instructor.AsyncInstructor:
    return instructor.from_openai(_openai())


def get_embedder() -> EmbeddingClient:
    # lo stesso modello per i documenti e per le domande: è la regola che non si viola
    # in locale il modello dà già la sua dimensione; a OpenAI la si chiede
    dimensioni = None if _locale() else EMBEDDING_DIM
    base = EmbeddingClient(_openai(), settings.embedding_model, dimensioni)
    redis = get_redis()  # con Redis, la cache davanti; senza, il client da solo
    return CachedEmbedder(base, redis) if redis is not None else base
