# LipariBank AI

Il servizio dell'assistente LipariBank: FastAPI su Python 3.12 e PostgreSQL 16 con pgvector. Da
questa giornata lo sportello risponde solo su quello che c'è scritto nei documenti di LipariBank,
dice da quale documento viene ogni cosa che afferma, e quando la risposta non c'è lo dice. Questo
ramo affianca alla ricerca vettoriale una ricerca per parole esatte, per i codici di procedura che
la vicinanza perde.

## Da zero

Servono **git**, **uv**, **Docker Desktop** avviato e, per i modelli, una delle due strade qui sotto.

```powershell
git clone https://github.com/GiampieroBarbaro/lipari-bank-ai/tree/g5-strada-2 lipari-bank-ai
cd lipari-bank-ai
git switch g5-strada-2
uv sync --locked
Copy-Item .env.example .env
$s = uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
(Get-Content .env) -replace '^JWT_SECRET=.*', "JWT_SECRET=$s" | Set-Content .env -Encoding ascii
Remove-Variable s
docker compose up -d                                              # Postgres 16 + pgvector
uv run alembic upgrade head
docker compose exec postgres createdb -U lipari lipari_ai_test    # il database dei test
uv run python -m scripts.seed_accounts
```

**I modelli.** Le misure di questo README sono fatte **in locale con Ollama**, senza chiave e senza
costo a token: `qwen2.5:3b` per le risposte, `bge-m3` per gli embedding (1024 numeri).

```powershell
ollama pull qwen2.5:3b
ollama pull bge-m3
```

e nel `.env`:

```
LLM_BASE_URL=http://localhost:11434/v1
LLM_TIMEOUT_S=120
DEFAULT_MODEL=qwen2.5:3b
EMBEDDING_MODEL=bge-m3
```

Con `LLM_BASE_URL` vuota il servizio usa OpenAI (`OPENAI_API_KEY`), e a `text-embedding-3-small`
chiede vettori da 1024 con `dimensions`: la colonna è la stessa per i due fornitori.

## Controlli

```powershell
uv run ruff check .
uv run mypy src scripts
uv run pytest
```

Atteso: ruff e mypy (strict) senza errori, **59 passed**. Nessun test chiama un modello vero: gli
embedding sono finti ma coerenti (le parole in comune avvicinano i testi), su un Postgres vero con
pgvector e l'indice HNSW.

## La prima mezz'ora: le quattro prove

Con il server avviato (`uv run uvicorn src.main:app --reload`) e i documenti ingeriti
(`uv run python scripts/ingest_docs.py`, cinque documenti, 11 passaggi):

| Prova | Domanda | Esito |
| --- | --- | --- |
| Fuori dai documenti | «Qual è il tasso del mutuo agevolato per giovani coppie?» | il rifiuto, `citations` vuota. Ma `tokens_used: 871`: un passaggio ha superato la soglia e il modello è stato chiamato; il rifiuto l'ha scritto il modello, non il codice (vedi la revisione) |
| Lo stesso documento due volte | ingestione ripetuta, poi «Quanto costa un bonifico SEPA allo sportello?» | 2 passaggi prima e dopo; una citazione, `commissioni_bonifico`, «€5.00» |
| La pagina ripetuta | `pagina_doppia.md`, poi «A che ora aprono le filiali il sabato?» | 1 passaggio invece di 2 (`senza_ripetizioni`), una citazione |
| La domanda vaga | «conto carta» | la soglia ha fatto passare dei passaggi; il modello ha risposto **senza nessun `[fonte-N]`** e con un importo sbagliato («€35.000» per €35.00). Corretto in questo ramo: una risposta senza fonti diventa il rifiuto |

## La linea di partenza

`evals/domande_recupero.jsonl`: dodici domande con il documento che contiene la risposta, otto in
prosa e quattro con un codice di procedura o di modulo (PRC-2047, AML-07, BLC-118, SOS-3).

```powershell
uv run python -m scripts.misura_recupero                   # prima: la sola ricerca vettoriale
uv run python -m scripts.misura_recupero --modo ibrida     # dopo: vettore + codici esatti
```

## Strada 2 — il RAG che cerca anche le parole

Per un embedding «PRC-2047» non somiglia a niente: nel passaggio che lo contiene la vicinanza della
domanda resta 0.327, sotto la soglia di 0.35, e il passaggio non arriva. La ricerca per parole lo trova
perché cerca la stringa, non il significato.

**Come è fatta:**
- `document_chunks.ricerca`: una colonna `tsvector` **generata da Postgres** (`to_tsvector('simple',
  content)`, `STORED`), con un indice GIN. Il codice non la scrive e non può dimenticarla; la migration
  `e3f4a1c8d2b6` la calcola anche per i passaggi già salvati. `simple` e non `italian`: niente radici
  e niente parole vuote, i codici restano interi.
- `codici()`: la ricerca per parole parte **solo per gli identificativi** che la domanda scrive
  (`[A-Za-z]{2,5}-\d{1,5}`). Senza codici la ricerca è identica a prima.
- `fondi()`: la **Reciprocal Rank Fusion**. Ogni lista dà `1 / (60 + posizione)` a ogni passaggio, e i
  punti si sommano. Un passaggio resta se supera la soglia di vicinanza **o** contiene il codice
  cercato. Ogni passaggio dice da dove viene: `trovato_per` è `vettore`, `parole` o `entrambi`.
- `RAGService.advise` usa `search_ibrida`.

**La misura** (le dodici domande, `k=5`, soglia 0.35, `bge-m3`):

| Recupero | Nei primi 5 | In prima posizione | Domande con codice | Domande in prosa |
| --- | --- | --- | --- | --- |
| Vettoriale (prima) | 10/12 | 10/12 | 2/4 | 8/8 |
| Ibrido (dopo) | **12/12** | **12/12** | **4/4** | 8/8 |

Il caso che spiega la strada è «Cosa prevede la procedura PRC-2047?». Il passaggio che contiene il
codice ha una vicinanza di **0.281**: per l'embedding è il meno simile dei passaggi in gara, e la sola
ricerca vettoriale mette prima un passaggio di un altro documento (0.327, sotto la soglia anche lui). Con le parole,
il passaggio giusto arriva primo, e ci arriva *nonostante* la vicinanza.

**Il test che dimostra la proprietà:**
`test_un_codice_esatto_porta_il_suo_passaggio_anche_sotto_la_soglia`. «BLC-118» sta nel documento
della carta, ma il suo vettore è lontano da quello del passaggio: la ricerca vettoriale non lo porta,
quella ibrida lo mette primo e dice che lo hanno trovato le parole. Se `search_ibrida` torna a essere
la sola `search`, il test cade. `test_senza_codici_la_ricerca_resta_quella_di_prima` prova che le
domande in prosa non cambiano.

**Tre righe sul disegno:**
1. Scelto: `tsvector` generato con indice GIN, ricerca per parole solo sui codici della domanda,
   fusione per posizione (RRF) invece che per punteggio.
2. Scartato: la somma dei punteggi (coseno da 0 a 1 contro `ts_rank` senza massimo: il peso sarebbe un
   numero inventato) e la ricerca per parole su tutta la domanda («tasso», «conto» portano passaggi
   anche alle domande fuori dai documenti, e il rifiuto senza modello smette di funzionare).
3. Come lo so: le domande con codice passano da 2/4 a 4/4, e in prima posizione si passa da 10/12 a
   12/12; le otto domande in prosa restano 8/8, nella stessa posizione.

## La demo di due minuti

1. «Quanto costa un bonifico SEPA allo sportello?»: €5.00, con la citazione di `commissioni_bonifico`.
2. «Qual è il tasso del mutuo agevolato per giovani coppie?»: il rifiuto.
3. `uv run python -m scripts.misura_recupero` e poi `--modo ibrida`: la riga di «Cosa prevede la
   procedura PRC-2047?», prima assente e dopo prima.

## Revisione del codice scritto con l'AI

Vedi [`docs/ai-review/G5.md`](docs/ai-review/G5.md).
