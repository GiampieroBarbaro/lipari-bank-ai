# src/llm/embedding_client.py — i vettori, dallo stesso modello per documenti e domande
import openai
from openai import AsyncOpenAI, omit

from src.config import EMBEDDING_DIM
from src.exceptions import LLMProviderError


class EmbeddingClient:
    def __init__(self, client: AsyncOpenAI, model: str, dimensions: int | None = None) -> None:
        self.client = client  # lo stesso della factory: un pool di connessioni per processo
        self.model = model
        # OpenAI accorcia i vettori di text-embedding-3 se glielo si chiede; Ollama no, e il suo
        # modello deve già produrre EMBEDDING_DIM numeri
        self.dimensions = dimensions

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """I vettori di più testi in una chiamata, nello stesso ordine dei testi."""
        try:
            response = await self.client.embeddings.create(
                model=self.model,
                input=texts,
                dimensions=self.dimensions if self.dimensions is not None else omit,
            )
        except openai.APIError as e:  # come la chat: un guasto del fornitore è un 502, non un bug
            raise LLMProviderError("openai", str(e)) from e
        vettori = [item.embedding for item in response.data]
        if any(len(v) != EMBEDDING_DIM for v in vettori):
            # un modello sbagliato si ferma qui, con il suo nome, invece che in un INSERT rifiutato
            trovati = len(vettori[0])
            raise LLMProviderError(
                "embedding", f"{self.model} produce {trovati} numeri, servono {EMBEDDING_DIM}"
            )
        return vettori

    async def embed_one(self, text: str) -> list[float]:
        return (await self.embed([text]))[0]
