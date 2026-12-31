# LipariBank AI

Il servizio dell'assistente LipariBank: FastAPI su Python 3.12 e PostgreSQL 16 in un container.
Da questa giornata ha una memoria: la conversazione sopravvive al riavvio, e i clienti, i conti e i
movimenti stanno in tabelle versionate con Alembic. Ogni lettura e ogni scrittura sui conti
filtra per il portafoglio dell'operatore che chiede.

## Da zero

Servono **git**, **uv** e **Docker Desktop** avviato (`docker ps` deve rispondere).

```powershell
git clone https://github.com/GiampieroBarbaro/lipari-bank-ai/tree/g3-strada-2 lipari-bank-ai
cd lipari-bank-ai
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

Se la porta 5432 è occupata da un altro Postgres, fermalo (`docker ps`, poi `docker stop <nome>`)
oppure mappa `"5433:5432"` in `docker-compose.yml` e allinea `DATABASE_URL` nel `.env`.

## Controlli

```powershell
uv run ruff check .
uv run mypy src scripts
uv run pytest
```

Atteso: ruff e mypy (strict) senza errori, **34 passed**. I test usano il database
`lipari_ai_test`, mai quello di sviluppo, e costruiscono lo schema dalle migration a ogni esecuzione.

## Le prove

| Prova | Comando | Esito |
| --- | --- | --- |
| La conversazione sopravvive al riavvio | due `POST /api/ai/chat` con lo stesso `session_id`, riavvio del server, terzo messaggio | 4 righe in `chat_messages` prima e dopo il riavvio; il terzo messaggio torna con lo stesso `session_id` |
| Il totale torna al centesimo | `curl.exe -s "localhost:8000/api/ai/accounts/IT60X0542811101000000123/spending?date_from=$DAL&date_to=$AL"` | mesi `271.91`, `425.32`, `19704.99`, totale `"20402.22"`, uguale alla somma fatta a mano |
| Un conto di un altro portafoglio non esiste | lo stesso, sul conto `IT60X0542811101000000789` di Anna Greco | `404 ACCOUNT_NOT_FOUND`, nessun nome nella risposta |
| La migration da zero | `docker compose down -v`, `docker compose up -d`, `uv run alembic upgrade head` | arrivata in fondo da sola su un database vuoto: seed creato, 34 passed |
| Nessuna query per messaggio | `test_venti_messaggi_due_query` | 20 messaggi letti con 2 query: la sessione, e i messaggi con un `IN` (`selectinload`) |
| Un'interruzione a metà non lascia niente | `test_un_errore_a_meta_non_lascia_niente` e i test della strada | il messaggio senza risposta, o il saldo senza il movimento, non restano |

Con `$AL = (Get-Date).ToString("yyyy-MM-dd")` e `$DAL = (Get-Date).AddDays(-90).ToString("yyyy-MM-dd")`.

**La prova del centesimo, e i tre decimali.** Le colonne degli importi sono `Numeric(12, 2)` e il
codice usa `Decimal`: le commissioni da 0.10 e 0.20 del seed danno 20402.22 esatto, mentre la
stessa somma accumulata in virgola mobile dà 20402.220000000016. Un importo con tre decimali,
scritto direttamente in tabella, viene arrotondato in silenzio (12.345 diventa 12.35). La mia
decisione: **si rifiuta prima di arrivare al database**. Il nuovo endpoint dei movimenti dichiara
`decimal_places=2` e risponde 422 su `12.345`: un movimento registrato deve essere quello che il
chiamante ha mandato.

## Decisione: chi chiude la transazione

Il commit sta **nel service**, una riga alla fine dell'operazione, come nella chat.
Chi legge `book_movement` vede dove il lavoro finisce, e il commit avviene prima della risposta: se
fallisce, il client riceve un 500 e non un 201 per un movimento che non c'è. Con il commit dopo lo
`yield` di `get_db`, FastAPI lo eseguirebbe a risposta partita, salvo `Depends(get_db, scope="function")`.
La prova è `test_se_il_commit_fallisce_il_client_lo_sa_e_non_resta_niente`: con il commit che
cade, la risposta è 500, e saldo e movimenti restano quelli di prima.

## Strada 2 — la transazione che attraversa due scritture

`POST /api/ai/accounts/{account_id}/movements` registra un movimento e aggiorna il saldo del conto:
o tutte e due le scritture, o nessuna.

```json
{"booking_date": "2026-12-24", "description": "Bonifico a Rossi", "amount": "-50.00"}
```

Risponde **201** con il movimento e il saldo nuovo. Un conto di un altro portafoglio risponde 404
come un conto che non esiste, e non viene toccato. Un importo con tre decimali o da zero risponde 422.

**Come è fatta:**
- `AccountRepository.add_to_balance`: un solo `UPDATE accounts SET balance = balance + :importo`,
  con il filtro per portafoglio nella `WHERE` e il nuovo saldo da `RETURNING`. Il database legge e
  scrive il saldo nello stesso istante, quindi due movimenti contemporanei non si perdono.
- `MovementRepository.add`: il movimento, con un `flush` per avere l'id.
- `AccountService.book_movement`: prima il saldo, poi il movimento, poi **un solo commit**.
  I repository non confermano niente.

**Provarla:**
```powershell
uv run pytest tests/test_g3_strada_2.py -v
uv run python -m scripts.misura_transazione
```
Lo script gira sul database **di test**, che svuota e ripopola.

**Misura** (`scripts/misura_transazione.py`): dieci movimenti da -50.00 interrotti fra la prima
scrittura (il saldo) e la seconda (il movimento), con due collocazioni del commit.

| Dove sta il commit | Scarto fra saldo e movimenti |
| --- | --- |
| In ogni repository, appena scritto il suo pezzo | -500.00 EUR: dieci saldi scalati senza movimento |
| Uno solo, nel service, alla fine | 0.00 EUR: il conto torna |

**Il test che dimostra la proprietà:** `test_se_la_seconda_scrittura_fallisce_il_saldo_non_cambia`
registra un movimento che va a buon fine, poi ne prova un secondo con la scrittura del movimento
che cade dopo l'aggiornamento del saldo: risposta 500, il saldo resta quello dopo il primo, i
movimenti sono gli stessi. Se si mette un commit dentro `add_to_balance`, il test cade.

**Tre righe sul disegno:**
1. Scelto: un UPDATE atomico per il saldo e un solo commit nel service, dopo le due scritture.
2. Scartato: il commit in ogni repository (la misura: -500.00 su dieci interruzioni) e il saldo
   letto in Python e riscritto, che con due richieste insieme perde un movimento.
3. Come lo so: lo scarto passa da -500.00 a 0.00 sullo stesso guasto, e quattro test lo provano
   sull'endpoint vero, compreso il commit che fallisce.

## La demo di due minuti

1. `curl.exe -s ".../IT60X0542811101000000123/movements?date_from=$DAL&date_to=$AL"`: i movimenti del
   trimestre, ognuno con `"owner": "Paolo Ferri"`.
2. `curl.exe -s ".../IT60X0542811101000000123/spending?date_from=$DAL&date_to=$AL"`: totale `20402.22`.
3. Lo stesso sul conto `IT60X0542811101000000789`: 404 e nessun nome.
4. Un messaggio in chat, il riavvio del server, un secondo messaggio con lo stesso `session_id`.

## Revisione del codice scritto con l'AI

Vedi [`docs/ai-review/G3.md`](docs/ai-review/G3.md).
