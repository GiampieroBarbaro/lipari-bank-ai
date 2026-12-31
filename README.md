# LipariBank AI

Il servizio dell'assistente LipariBank: FastAPI su Python 3.12 e PostgreSQL 16 in un container.
Da questa giornata lo sportello parla: un modello vero risponde dietro il contratto `LLMProvider`
(OpenAI o Anthropic, scelti da una variabile), la conversazione ha una storia, il costo di ogni
messaggio è scritto nel database, e un tetto giornaliero rifiuta di rispondere invece di continuare
a spendere. Questo ramo porta il tetto **a due livelli**, per operatore e per servizio, senza race
condition.

## Da zero

Servono **git**, **uv** e **Docker Desktop** avviato (`docker ps` deve rispondere).

```powershell
git clone https://github.com/GiampieroBarbaro/lipari-bank-ai/tree/g4-strada-3 lipari-bank-ai
cd lipari-bank-ai
git switch g4-strada-3
uv sync --locked
Copy-Item .env.example .env
$s = uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
(Get-Content .env) -replace '^JWT_SECRET=.*', "JWT_SECRET=$s" | Set-Content .env -Encoding ascii
Remove-Variable s
```

Il database, lo schema e i dati di prova:

```powershell
docker compose up -d                                              # Postgres 16 + pgvector
uv run alembic upgrade head                                       # lo schema, dalle migration
docker compose exec postgres createdb -U lipari lipari_ai_test    # il database dei test
uv run python -m scripts.seed_accounts                            # 2 clienti, 3 conti, 40 movimenti
uv run uvicorn src.main:app --reload
```

Per parlare con un modello vero serve la chiave del fornitore nel `.env` (`OPENAI_API_KEY`, e
`ANTHROPIC_API_KEY` per l'altro): il codice la legge solo da lì. Senza chiave la chat risponde
**503 `LLM_NOT_CONFIGURED`** e dice quale variabile manca. Il fornitore si sceglie con
`DEFAULT_MODEL` (`gpt-4o-mini`, oppure un modello `claude-...`). L'output strutturato della
categorizzazione resta sull'SDK di OpenAI, con Instructor, qualunque sia il fornitore della chat.

## Controlli

```powershell
uv run ruff check .
uv run mypy src scripts
uv run pytest
```

Atteso: ruff e mypy (strict) senza errori, **48 passed**. Nessun test chiama un modello vero:
usano API finte a livello HTTP, o un modello finto dietro il Protocol. I test usano il database
`lipari_ai_test`, mai quello di sviluppo, e costruiscono lo schema dalle migration a ogni esecuzione.

## Le prove

| Prova | Come | Esito |
| --- | --- | --- |
| La prova del contratto: stesso servizio, altro fornitore | `DEFAULT_MODEL` da `gpt-4o-mini` a un modello `claude-...`, la stessa domanda | **misura non eseguita, senza chiave**. Con i finti, `test_il_gemello_traduce_la_stessa_conversazione` e `test_gli_strumenti_nelle_due_lingue` fanno la stessa conversazione sui due SDK senza toccare service, endpoint o tipi |
| Il conto di Anna lo rifiuta lo strumento | domanda con `IT60X0542811101000000789` in chiaro | dal vivo **non eseguita, senza chiave**. `test_il_conto_di_un_altro_portafoglio_lo_rifiuta_lo_strumento`: lo strumento risponde «conto non disponibile», il saldo non esce, nel log c'è `strumento_negato` |
| Il tetto a zero | `DAILY_BUDGET_EUR=0`, una domanda | `test_il_tetto_a_zero_rifiuta_prima_di_chiamare_il_modello`: **429 `RATE_LIMIT`** con `Retry-After`, e il modello non viene chiamato |
| Lo schema che il modello non rispetta | un movimento incomprensibile alla categorizzazione | `test_instructor_ritenta_e_ogni_tentativo_e_una_chiamata`: Instructor ritenta, ogni tentativo è una chiamata contata; fuori schema dopo i tentativi è un **502**, non una categoria inventata |
| La rete che cade a metà di uno stream | | scelta: **niente nel database**. I messaggi si salvano solo dopo l'ultimo pezzo (`test_lo_stream_manda_json_salva_dopo_e_un_404_resta_un_404`); la prenotazione del tetto si libera se l'errore arriva dal fornitore (vedi la revisione per il caso del client che chiude) |

## Strada 3 — il tetto che non spegne tutto

Il tetto del cancello è uno solo, per tutto il servizio, e si controlla leggendo lo speso: quando
il budget finisce si ferma tutto, e con traffico si sfora, perché le richieste contemporanee
leggono tutte lo stesso numero prima che una qualunque scriva il suo costo.

**Due livelli, in `.env`:**

```
DAILY_BUDGET_EUR=5.00          # il servizio intero: il tetto duro
USER_DAILY_BUDGET_EUR=1.00     # ogni operatore: uno che esagera si ferma da solo
CHAT_RESERVATION_EUR=0.01      # quanto si prenota prima di una domanda
```

Un operatore al suo tetto riceve **429** con il messaggio «Tetto di spesa giornaliero
dell'operatore raggiunto»; gli altri continuano a lavorare. Al tetto del servizio il messaggio dice
«del servizio». Il codice d'errore resta `RATE_LIMIT`, con `Retry-After` fino a mezzanotte UTC.

**Come è fatta:**
- `daily_spend` (migration `b3f19a2c7d41`): una riga per giorno e operatore, più la riga `*` del
  servizio, con `spent_eur` (speso confermato) e `reserved_eur` (in volo).
- `SpendRepository.reserve`: un solo `INSERT ... ON CONFLICT DO UPDATE SET reserved = reserved + :stima
  WHERE spent + reserved + :stima <= :tetto RETURNING`. Il controllo e la scrittura sono la stessa
  istruzione: Postgres blocca la riga, e chi arriva dopo rivaluta la `WHERE` sul valore aggiornato.
  È l'`UPDATE balance = balance + :importo` della G3, applicato al denaro che si spende.
- `Budget.prenota`: prima la riga del servizio, poi quella dell'operatore, sempre in quest'ordine
  (così due transazioni non si aspettano a vicenda), e **commit subito**: i lucchetti non restano
  presi per i secondi della risposta del modello.
- `Budget.salda`: a risposta finita, la prenotazione esce e il costo vero entra, **nella stessa
  transazione dei messaggi** che quel costo lo hanno prodotto.
- `Budget.rilascia`: se la richiesta fallisce, la prenotazione torna disponibile e resta contato
  solo quello che i giri già riusciti hanno speso.

**Provarla:**
```powershell
uv run pytest tests/test_g4_strada_3.py -v
uv run python -m scripts.misura_tetto
```
Lo script gira sul database **di test**, che svuota, con un modello finto: niente chiave, niente spesa.

**Misura** (`scripts/misura_tetto.py`): tetto del servizio 0.05 EUR, 20 domande nello stesso
istante da 0.01 EUR ciascuna, un modello che risponde in 0.2 secondi. Ne dovrebbero passare 5.

| Controllo | Servite | Speso | Sforamento |
| --- | --- | --- | --- |
| Leggi-poi-decidi (il `CostTracker` del cancello) | 20/20 | 0.20 EUR | **+300%** |
| Prenotazione atomica (la strada) | 5/20 | 0.05 EUR | **+0%** |

**Il test che dimostra la proprietà:** `test_venti_richieste_contemporanee_non_sforano_il_tetto`
lancia 20 domande insieme, ognuna con la sua sessione come in FastAPI, contro un tetto da 5: ne
passano 5, il modello è chiamato 5 volte, e il registro dice speso = tetto con niente in volo.
Se `reserve` diventa una lettura seguita da un controllo in Python, il test cade con `20 == 5`.

**Tre righe sul disegno:**
1. Scelto: una prenotazione atomica nel database, su due righe (servizio e operatore), saldata con
   il costo vero nella transazione dei messaggi.
2. Scartato: il controllo leggi-poi-decidi del cancello (+300% sotto 20 richieste insieme), un lock
   tenuto per tutta la chiamata al modello (serializza il servizio per secondi), e un contatore in
   memoria (con due processi uvicorn ognuno vede metà della spesa).
3. Come lo so: lo sforamento passa da +300% a +0% sullo stesso carico, e il test cade con `20 == 5`
   appena si toglie l'atomicità.

## Decisione: dove si conta il costo

Il **provider calcola** il costo di ogni chiamata, perché è il solo che vede i token del suo SDK;
il **service somma i giri** e lo salva accanto al messaggio, perché è il solo che sa a quale
conversazione appartiene; il **`Budget` prenota e salda** nel registro, nella stessa transazione.
Ho spostato la lettura: il `CostTracker` sommava i messaggi a posteriori, e quel numero arriva
sempre dopo la spesa, quindi non può fermare chi è già in volo (la misura: +300%).

## La demo di due minuti

1. `uv run python -m scripts.misura_tetto`: le due righe, +300% e +0%.
2. `uv run pytest tests/test_g4_strada_3.py -v`: l'operatore al suo tetto riceve 429, il collega
   no; un errore del modello libera la prenotazione.
3. Con una chiave: la stessa domanda su `gpt-4o-mini` e su Claude con i due costi accanto, poi la
   domanda sul saldo e quella sul conto di Anna (**non eseguita, senza chiave**).

## Revisione del codice scritto con l'AI

Vedi [`docs/ai-review/G4.md`](docs/ai-review/G4.md).
