# LipariBank AI

Il servizio dell'assistente LipariBank: FastAPI su Python 3.12, configurazione validata all'avvio,
una sonda `/health` che dice in quale ambiente gira e quali credenziali ci sono, senza mostrarle.

## Da zero, in quattro passi

Servono **git** e **uv** (uv gestisce anche Python: non serve installarlo a parte).
Controlla con `git --version` e `uv --version`. Se git manca: <https://git-scm.com/downloads>.
Se uv manca:

```powershell
# Windows (PowerShell)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```
```bash
# Linux / Mac
curl -LsSf https://astral.sh/uv/install.sh | sh
```

**1. Clona e installa** (Python 3.12 lo scarica uv, la versione è fissata in `.python-version`):
```powershell
git clone https://github.com/GiampieroBarbaro/lipari-bank-ai/tree/g1-strada-2 lipari-bank-ai
cd lipari-bank-ai
uv sync --locked
```
`--locked` installa esattamente le versioni di `uv.lock`; se il lock non è allineato a
`pyproject.toml` si ferma invece di risolvere di nuovo.

**2. Configura.** Copia l'esempio e genera il segreto dei token **direttamente nel file**, senza
stamparlo:
```powershell
# Windows (PowerShell)
Copy-Item .env.example .env
$s = uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
(Get-Content .env) -replace '^JWT_SECRET=.*', "JWT_SECRET=$s" | Set-Content .env -Encoding ascii
Remove-Variable s
```
```bash
# Linux / Mac
cp .env.example .env
sed -i.bak "s|^JWT_SECRET=.*|JWT_SECRET=$(uv run python -c 'import secrets; print(secrets.token_urlsafe(48))')|" .env && rm .env.bak
```
`DATABASE_URL` può restare quello dell'esempio: oggi nessuno si collega al database.
Le chiavi dei modelli (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`) per ora possono restare vuote.
Il file `.env` è nel `.gitignore` e non va mai committato.

**3. Avvia:**
```powershell
uv run uvicorn src.main:app --reload
```
Deve comparire `Application startup complete.`

Il terminale resta occupato dal server: lascialo aperto.

**4. Verifica**, da un secondo terminale (va bene qualsiasi cartella):
```powershell
curl.exe localhost:8000/health     # su Linux/Mac: curl localhost:8000/health
```
```json
{"status":"UP","timestamp":"...","app_name":"LipariBank AI","version":"1.0.0",
 "environment":"development","credentials":{"openai":false,"anthropic":false}}
```
La documentazione delle API è su <http://localhost:8000/docs>.

## Controlli

Dalla cartella del progetto (`cd lipari-bank-ai`), anche con il server fermo:

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest
```
Atteso: ruff e mypy (strict) senza errori, **6 passed**. I test girano anche senza `.env`:
`conftest.py` fornisce i due valori obbligatori.

> Nota per Windows: `curl` in PowerShell è un'altra cosa, usa `curl.exe`. Per aggiungere righe
> ai file usa `Add-Content`, non `>>`: in Windows PowerShell 5.1 `>>` scrive in UTF-16 e git non
> legge più il `.gitignore`.

## Cosa non deve accadere: le tre prove

| Prova | Cosa ho fatto | Cosa è uscito |
|---|---|---|
| Variabile obbligatoria mancante | `#` davanti a `JWT_SECRET` nel `.env`, `uv run uvicorn src.main:app` | `JWT_SECRET: manca. Ci va un segreto di almeno 32 caratteri: …`, processo uscito con codice 1, nessun traceback |
| Variabile presente ma vuota | `JWT_SECRET=` | `JWT_SECRET: valore non valido (String should have at least 32 characters)` |
| `/health` senza chiave del modello | `OPENAI_API_KEY=` vuota | `"credentials":{"openai":false,…}`: dice che manca, nessun valore né pezzo di valore (lo verifica anche `test_la_sonda_dice_quali_chiavi_ci_sono_senza_mostrarle`) |
| Valore del tipo sbagliato | `MAX_TOKENS_PER_REQUEST=duemila` | `MAX_TOKENS_PER_REQUEST: valore non valido (Input should be a valid integer, …)` |

Il riavvio per queste prove va fatto **senza** `--reload`: con `--reload` il processo che sorveglia
i file resta vivo dopo l'errore, e non legge le modifiche al `.env`.

## Prova della ricostruzione

**Lettura alla lettera** (fatta con l'assistente nel ruolo di collega appena arrivato, senza
eseguire i comandi): il primo blocco era **prima del passo 1**. Il README diceva «serve solo uv»,
ma il primo comando è `git clone`, e su una macchina pulita git può mancare; subito dopo, il
comando conteneva `<URL-del-repository>` invece dell'indirizzo vero. Corretti tutti e due, insieme
a due punti minori: non era detto che il terminale del server resta occupato, né da quale cartella
lanciare i controlli.

**Ricostruzione vera:** ho cancellato `.venv`, clonato il ramo in una cartella nuova e rifatto
tutto seguendo solo questo README.

- **Tempo:** 7 minuti, dal `git clone` ai 6 test verdi (Windows, uv già installato).
- **Primo punto in cui mi sono bloccato:** nessuno.

## Decisione: dove stanno ruff, mypy e pytest

Le ho messe nel gruppo di sviluppo (`[dependency-groups]`, con `uv add --dev`), non in
`[project.optional-dependencies]`.
Un collega installa tutto con `uv sync`, senza dover sapere che esiste un extra `dev`
(`uv sync --extra dev`); per l'immagine di produzione `uv sync --no-dev` le esclude.
Un extra opzionale fa parte dei metadati pubblicati del progetto ed è pensato per funzioni facoltative
per gli utenti: gli strumenti di chi sviluppa non sono una funzione del progetto.

## Strada 2 — un controllo che vale solo in produzione

Con `ENVIRONMENT=production` la configurazione rifiuta ciò che in sviluppo va bene:
`DEBUG=true`, un database su `localhost` o su un indirizzo di loopback (127.x, `::1`, `0.0.0.0`),
e il segreto dei test come `JWT_SECRET`. In sviluppo gli stessi valori passano.

**Provarla:**
```powershell
uv run pytest tests/test_g1_strada_2.py -v
uv run python scripts/misura_produzione.py
```
Oppure dal vivo, con il proprio `.env` di sviluppo:
```powershell
$env:ENVIRONMENT = "production"; $env:DEBUG = "true"
uv run uvicorn src.main:app        # si ferma: DEBUG e DATABASE_URL respinti, in un solo messaggio
Remove-Item Env:ENVIRONMENT, Env:DEBUG   # da fare sempre: altrimenti anche pytest parte "in produzione"
```

**Misure** (`scripts/misura_produzione.py`, stesso comando prima e dopo):

| | su `main` | sul ramo `g1-strada-2` |
|---|---|---|
| Valori di sviluppo respinti in produzione | 0 su 4 | 4 su 4 |
| Configurazione di produzione vera accettata | sì | sì |
| Tutti i problemi segnalati in un solo avvio | no | sì |

**Il test che dimostra la proprietà:**
`test_in_produzione_i_valori_di_sviluppo_sono_respinti_tutti_insieme` costruisce una
configurazione di produzione con i tre valori di sviluppo e verifica che `spiega()` nomini
DEBUG, DATABASE_URL e JWT_SECRET, senza riportare né il segreto né la stringa del database.
Se si toglie una delle tre regole, oppure `hide_input_in_errors`, il test cade. L'altro test
controlla il contrario: gli stessi valori in sviluppo passano, e una produzione corretta parte.

**Tre righe sul disegno:**
1. Scelto: tre validatori di campo, uno per variabile, che leggono `environment` già validato.
   Ogni errore porta il nome della variabile, e un solo avvio li segnala tutti (3 su 3 nel test).
2. Scartato: un `model_validator`, perché il suo errore non ha un campo (`loc` vuoto) e `spiega()`,
   che legge `loc[0]`, cadrebbe in un traceback; e un controllo in `main.py`, che gli script e gli
   altri punti d'ingresso salterebbero.
3. Il numero: 0 su 4 valori di sviluppo respinti su `main`, 4 su 4 sul ramo, con la produzione vera
   ancora accettata e i 4 test della giornata ancora verdi.

**Modifiche fuori dal file della strada:** `src/sviluppo.py` tiene il segreto dei test in un solo
posto (lo usano `conftest.py` e la regola di produzione); `hide_input_in_errors=True` in
`Settings` evita che un errore su `JWT_SECRET` o `DATABASE_URL` riporti il valore letto.

## Revisione del codice scritto con l'AI

Vedi [`docs/ai-review/G1.md`](docs/ai-review/G1.md).
