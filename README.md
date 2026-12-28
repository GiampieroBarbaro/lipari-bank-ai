

## Strada 4 — il tempo massimo, scelto da me

Nel cancello solo la generazione ha un tetto (`asyncio.timeout`). Sulla riscrittura e sugli
embedding decidono il timeout e i tentativi dell'SDK: con `timeout=20.0` e `max_retries=2`, una
fase con il fornitore giù aspetta circa 3 × 20 secondi, più le attese fra un tentativo e l'altro.

**Come è fatta:**
- `TettiFasi`: un tetto per fase, letto da `REWRITE_TIMEOUT_S`, `EMBEDDING_TIMEOUT_S` e
  `RETRIEVAL_TIMEOUT_S`. Ogni tetto avvolge la fase intera con `asyncio.timeout`, **retry dell'SDK
  compresi**. La generazione tiene il suo, `TIMEOUT_GENERAZIONE_S`.
- **La riscrittura è facoltativa:** fuori tempo si cerca con la domanda originale, la cache resta
  vuota (la prossima volta si riprova), e la risposta lo dice.
- **Embedding e recupero sono indispensabili:** fuori tempo diventano subito un 502
  `LLM_PROVIDER_ERROR` e un 503 `RETRIEVAL_TIMEOUT`, invece di un'attesa che finisce comunque in
  errore.
- **La degradazione non è più silenziosa:** `AdviceResponse.fasi_saltate` elenca le fasi saltate
  (`riscrittura`, `generazione`), e lo stesso elenco è nella riga di log `advice_completata`. Anche
  il ripiego del riscrittore **per errore**, che prima era invisibile a chi chiamava, ora si dichiara:
  `QueryRewriter.rewrite_con_esito` restituisce la domanda e se la riscrittura è stata saltata.
- Lo SLA con i tetti predefiniti: 2 + 5 + 3 + 10 = **20 secondi** al massimo.

**Provarla:**
```powershell
uv run pytest tests/test_g6_strada_4.py -v
uv run python -m scripts.misura_tempo_peggiore
```

**La misura** (`scripts/misura_tempo_peggiore.py`): un server TCP in locale accetta la connessione e
non risponde mai, cioè il fornitore giù. L'SDK di OpenAI ci parla come a un fornitore vero, con il
timeout della factory (20 s) e 2 tentativi in più. Nessuna chiave e nessun database.

| `/advice` con il fornitore giù | Tempo prima della risposta | Esito |
| --- | --- | --- |
| Senza tetti (cancello) | **122.8 s** | 502 `LLM_PROVIDER_ERROR` |
| Con i tetti (strada 4) | **7.0 s** | 502 `LLM_PROVIDER_ERROR` |

Lo stesso errore, ma con un'attesa molto diversa: la riscrittura viene saltata a 2 secondi invece
che dopo tre tentativi, e l'embedding fallisce a 5 secondi invece che dopo altri tre.

**Il test che dimostra la proprietà:**
`test_una_riscrittura_appesa_si_salta_e_la_risposta_lo_dice`. Con un riscrittore che non risponde
mai, la risposta arriva entro il tetto, cerca con la domanda originale, cita il documento giusto e
dice `fasi_saltate: ["riscrittura"]`. Se si toglie il tetto della riscrittura, la domanda resta
appesa e il test cade per `TimeoutError`. L'ho verificato togliendolo.

**Tre righe sul disegno:**
1. Scelto: un tetto per fase con `asyncio.timeout` attorno alla fase intera, retry compresi; le fasi
   facoltative si saltano e lo dicono, quelle indispensabili falliscono presto.
2. Scartato: un timeout unico sull'endpoint (la riscrittura si mangerebbe il tempo della
   generazione, e non si saprebbe quale fase era lenta) e alzare o abbassare il timeout dell'SDK
   (vale per ogni chiamata del client, e i tentativi lo moltiplicano comunque).
3. Come lo so: con il fornitore giù la stessa domanda passa da 122.8 s a 7.0 s prima della risposta.

