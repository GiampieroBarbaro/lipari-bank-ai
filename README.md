# LipariBank AI

Il servizio dell'assistente LipariBank: FastAPI su Python 3.12. Oggi espone la chat (un'eco),
il glossario interno, la **categorizzazione** di un movimento e l'**importazione** dell'estratto
dei movimenti in CSV. Ogni errore esce in una sola busta.

## Da zero, in quattro passi

Servono **git** e **uv** (uv gestisce anche Python). Controlla con `git --version` e `uv --version`.
Se uv manca: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
(Windows) oppure `curl -LsSf https://astral.sh/uv/install.sh | sh` (Linux/Mac).

**1. Clona e installa**
```powershell
git clone https://github.com/GiampieroBarbaro/lipari-bank-ai/tree/g2-strada-3 lipari-bank-ai
cd lipari-bank-ai
uv sync --locked
```

**2. Configura:** copia l'esempio e scrivi il segreto dei token direttamente nel file.
```powershell
Copy-Item .env.example .env
$s = uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
(Get-Content .env) -replace '^JWT_SECRET=.*', "JWT_SECRET=$s" | Set-Content .env -Encoding ascii
Remove-Variable s
```
Su Linux/Mac: `cp .env.example .env` e poi incolla in `JWT_SECRET=` l'output di
`uv run python -c "import secrets; print(secrets.token_urlsafe(48))"`.
`CORS_ORIGINS` è una lista e si scrive in JSON: `CORS_ORIGINS=["http://localhost:5173"]`.

**3. Avvia** (il terminale resta occupato dal server):
```powershell
uv run uvicorn src.main:app --reload
```

**4. Verifica**, da un secondo terminale: `curl.exe localhost:8000/health` (su Linux/Mac `curl`).
La documentazione delle API è su <http://localhost:8000/docs>.

## Controlli

Dalla cartella del progetto:
```powershell
uv run ruff check .
uv run mypy src
uv run pytest
```
Atteso: ruff e mypy (strict) senza errori, **21 passed**.

## Il contratto

| Endpoint | Ingresso | Uscita |
|---|---|---|
| `POST /api/ai/categorize` | `description`, `amount` (> 0), `currency` (3 lettere, EUR se non detta) | `category`, `subcategory`, `confidence` (0–1), `reasoning` |
| `POST /api/ai/movements/import` | CSV in `multipart/form-data`, campo `file`, intestazione `date,description,amount,currency`; intestazione facoltativa `Idempotency-Key` | `imported_count`, `problems` (`row`, `reason`) |

Ogni errore, del dominio, del framework, della validazione o imprevisto, esce nella stessa busta:
`timestamp`, `status`, `error` (il codice stabile), `message`, `path`, `details`.

## Le nove prove

Tutte lanciate a mano, server acceso, dalla cartella del progetto. I file sono in `prove/`.

| # | Prova | Comando | Esito |
|---|---|---|---|
| 1 | La chat risponde | `curl.exe -s -X POST localhost:8000/api/ai/chat -H "Content-Type: application/json" --data-binary "@prove/chat.json"` | `"reply":"Echo: Ciao!"` |
| 2 | Una bolletta è riconosciuta, con la confidenza | `curl.exe -s -X POST localhost:8000/api/ai/categorize -H "Content-Type: application/json" --data-binary "@prove/categorize-ok.json"` | `UTILITIES / ENERGY`, `confidence 0.8`, «Parola chiave «enel»» |
| 3 | L'id di richiesta torna uguale | `curl.exe -si localhost:8000/health -H "X-Request-Id: ops-2026-0042"` | `x-request-id: ops-2026-0042` |
| 4 | La pagina nel browser ottiene la risposta | `uv run python -m http.server 5173 --directory client`, poi <http://localhost:5173> | `200` con `UTILITIES` |
| 5 | Un corpo invalido dice quali campi, nella busta | `... --data-binary "@prove/categorize-sbagliata.json"` | `422 VALIDATION_ERROR`, `details`: `amount: Input should be greater than 0`, `currency: String should match pattern '^[A-Z]{3}$'` |
| 6 | Nessun dettaglio interno nell'errore | le risposte delle prove 5, 8, 9 | nessun `Traceback`, nessun percorso, e il valore sbagliato (`"euro"`) non viene rimandato |
| 7 | 200 righe, 7 sbagliate: il conto torna | `curl.exe -s -X POST localhost:8000/api/ai/movements/import -F "file=@prove/estratto-200.csv"` | `imported_count 193`, problemi alle righe 2, 31, 60, 89, 118, 147, 176 |
| 8 | Un file vuoto non fa cadere il server | `... -F "file=@prove/vuoto.csv"` | `422 INVALID_FILE`, «Il file è vuoto» |
| 9 | Un file che non è un CSV nemmeno | `... -F "file=@prove/non-un-csv.png"` | `422 INVALID_FILE`, «Il file non è testo UTF-8: non è un CSV» |

Dalla prova 4: con <http://127.0.0.1:5173> la richiesta non parte, perché per il browser è
un'altra origine, non ammessa da `CORS_ORIGINS`.

## Decisione: righe buone importate, righe sbagliate dichiarate

Tengo la scelta del servizio: su 200 righe con 7 sbagliate si importano le 193 buone e si
elencano le 7, ognuna con il numero di riga e il motivo. Chi carica è un ufficio che manda un file
al giorno: rifiutare tutto bloccherebbe 193 movimenti giusti per un errore di battitura, e la
risposta dovrebbe comunque elencare le righe da correggere.
Cosa fare adesso, per l'ufficio: correggere le righe elencate e rimandare **solo quelle**, in un
file nuovo. Rimandare il file intero corretto conterebbe di nuovo le 193 righe già entrate (vedi
il rilievo non corretto in `docs/ai-review/G2.md`).

## Strada 3 — l'import che si può rilanciare

Lo stesso file caricato due volte non raddoppia il conto. «Lo stesso file» vuol dire:
- **la stessa `Idempotency-Key`**, dichiarata dal chiamante: è un nuovo tentativo dello stesso
  caricamento. La stessa chiave con un contenuto diverso dà **409 `IDEMPOTENCY_CONFLICT`**,
  nella busta;
- **lo stesso contenuto**, byte per byte (impronta SHA-256), anche senza chiave e con un altro nome.

La seconda volta la risposta è **la stessa della prima**, con l'intestazione
`Idempotent-Replayed: true`, e nessuna riga entra di nuovo. Per ora si ricorda in memoria
(gli ultimi 1000 file), come chiede la giornata.

**Provarla:**
```powershell
uv run pytest tests/test_g2_strada_3.py -v
uv run python scripts/misura_rilancio.py
```
Dal vivo, due volte lo stesso comando: la seconda risposta ha `idempotent-replayed: true`.
```powershell
curl.exe -si -X POST localhost:8000/api/ai/movements/import -H "Idempotency-Key: ops-2026-12-22" -F "file=@prove/estratto-200.csv"
```
Il server va riavviato prima della prova dal vivo, se il file è già stato caricato.

**Misure** (`scripts/misura_rilancio.py`, stesso comando prima e dopo):

| | su `main` | sul ramo `g2-strada-3` |
|---|---|---|
| Righe entrate caricando 3 volte lo stesso estratto (stessa chiave, senza chiave, rinominato) | 579 | 193 |
| Stessa chiave con un file diverso | accettato | rifiutato (409) |

**Il test che dimostra la proprietà:**
`test_lo_stesso_file_caricato_di_nuovo_non_raddoppia_il_conto` carica tre volte lo stesso
estratto (stessa chiave, poi senza chiave e con un altro nome), verifica che le tre risposte
siano uguali, che la seconda e la terza dichiarino il replay e che il conto resti 193, poi prova
la stessa chiave con un file diverso: 409, e il conto non si muove.

**Tre righe sul disegno:**
1. Scelto: chiave dichiarata dal chiamante, come nei sistemi di pagamento, più l'impronta del
   contenuto come rete per chi ricarica il file senza chiave. Il replay sta in un'intestazione,
   così il corpo resta il contratto di prima.
2. Scartato: il nome del file, che ogni mattina è lo stesso («estratto.csv») per contenuti diversi
   e cambia («estratto (1).csv») per lo stesso contenuto. Avrebbe sbagliato nei due versi.
3. Come lo so: 579 righe contate su `main` con tre caricamenti dello stesso estratto, 193 sul
   ramo, che sono le righe vere; la chiave riusata per un altro file passa da accettata a 409.

**Modifiche fuori dal file della strada:** `IdempotencyConflictError` in `src/exceptions.py`;
l'endpoint riceve il registro con `Depends(get_registro)`, così i test usano un registro vuoto.

## Bonus — gli esempi in Swagger

`POST /api/ai/movements/import` dichiara con `responses={...}` un esempio per ogni risposta:
**200** (righe importate e problemi con il numero di riga), **409** (`IDEMPOTENCY_CONFLICT`) e
**422** (`INVALID_FILE`), gli ultimi due nella busta unica. Si vedono su
<http://localhost:8000/docs>, aprendo l'endpoint, nella sezione «Responses».
Sono documentazione: le risposte vere le producono il servizio e gli handler, e gli esempi sono
copiati da risposte reali delle prove.

## La demo di due minuti

1. **Il file caricato e il conto che torna:**
   `curl.exe -si -X POST localhost:8000/api/ai/movements/import -H "Idempotency-Key: ops-2026-12-22" -F "file=@prove/estratto-200.csv"`
   → `imported_count: 193`, sette problemi.
2. **Una riga sbagliata segnalata col suo numero:** nella stessa risposta, `{"row": 31,
   "reason": "amount: Input should be greater than 0"}`; aprendo `prove/estratto-200.csv`,
   la riga 31 ha l'importo `-1`.
3. **Lo stesso file di nuovo:** stesso comando, stessa risposta, con `idempotent-replayed: true`.
   Niente è entrato due volte.
4. **La stessa richiesta dal browser:** <http://localhost:5173> (servita con
   `uv run python -m http.server 5173 --directory client`), «Classifica» → `200` con `UTILITIES`.
5. **Un file sbagliato non fa cadere niente:** `-F "file=@prove/vuoto.csv"` → `422 INVALID_FILE`.

## Revisione del codice scritto con l'AI

Vedi [`docs/ai-review/G2.md`](docs/ai-review/G2.md).
