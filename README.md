# LipariBank AI Assistant

L'assistente per i consulenti di filiale di LipariBank, progetto del bootcamp «Python AI Powered» di Lipari Consulting.
Risponde alle domande sulle regole della banca citando le circolari (RAG con pgvector), e ogni ruolo vede solo i documenti che gli spettano.
Un agente legge conti e movimenti del portafoglio dell'operatore e apre segnalazioni alla Compliance; sopra i 5.000 euro si ferma e aspetta l'approvazione di un responsabile.
Ogni chiamata al modello finisce nel registro dei costi, con chi l'ha fatta; il rapporto è riservato a risk_lead e admin.
Gira in locale con Ollama (qwen2.5:7b per le risposte, bge-m3 per gli embedding): nessuna chiave a pagamento.

## Come si avvia

Servono **Docker Desktop** acceso e **Ollama** acceso sullo stesso PC, con i due modelli già scaricati (la prima volta, alcuni GB):

```powershell
ollama pull qwen2.5:7b
ollama pull bge-m3
```

Poi, nella cartella del progetto:

```powershell
Copy-Item .env.example .env
```

e nel `.env` va un segreto nuovo al posto di `JWT_SECRET=cambiami…`. Questo comando lo genera
e lo scrive nel file senza mostrarlo, e non richiede né Python né uv:

```powershell
$b = New-Object byte[] 48; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
$s = [Convert]::ToBase64String($b) -replace '[+/=]', ''
$t = [IO.File]::ReadAllText("$PWD\.env")
[IO.File]::WriteAllText("$PWD\.env", ($t -replace '(?m)^JWT_SECRET=.*$', "JWT_SECRET=$s"), [Text.UTF8Encoding]::new($false))
Remove-Variable s, b
Select-String -Path .env -Pattern '^JWT_SECRET=cambiami' -Quiet    # False: il segnaposto non c'è più
```

Il valore d'esempio («cambiami…») è rifiutato apposta: l'applicazione non parte e dice perché. Il resto del `.env.example` è già pronto per Ollama: `DEFAULT_MODEL=qwen2.5:7b`, `EMBEDDING_MODEL=bge-m3`, `LLM_TIMEOUT_S=120` (su CPU una risposta può superare i 20 secondi), `POSTGRES_PASSWORD=lipari` solo per questo ambiente.

```powershell
docker compose up --build -d
```

La prima volta richiede qualche minuto (immagini, dipendenze, indice dei documenti).

## Come si verifica che funzioni

```powershell
docker compose ps -a
```

Attesi: `api`, `cache` e `db` in stato `(healthy)` (l'api ci arriva in circa 20 secondi); `migrate` e `seed` in stato `Exited (0)`. Il log del seed (`docker compose logs seed`) elenca 3 utenti, 2 clienti e i 10 documenti indicizzati.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\smoke.ps1
```

Lo smoke attraversa il sistema dall'esterno: sonde, login di tre ruoli, permessi sui documenti, agente, cache, rapporto dei costi. **Risultato atteso: 9 controlli su 10.** L'unico `NO` è «advice di Marco» su «ven ok?»: il documento giusto viene recuperato, ma qwen 7b risponde che non ha trovato informazioni. È un limite noto del modello locale (vedi `docs/ai-review/G10.md`), non un guasto.

Utenti di prova (password `bootcamp`, solo per questo ambiente): `mbianchi` operatore, `grossi` compliance, `lverdi` risk. La documentazione dell'API è su http://localhost:8000/docs.

Per fermare tutto: `docker compose stop`. Non `docker compose down -v`, che cancella anche i dati.

## Per lo sviluppo e i test

Serve [uv](https://docs.astral.sh/uv/). I test usano un Postgres a parte, sulla porta 5432, e non chiamano nessun modello: passano anche senza rete.

```powershell
docker compose --profile sviluppo up -d postgres
uv sync
uv run pytest -q              # 135 test, circa 45 s
uv run ruff check . ; uv run mypy src tests evals scripts liparibank_mcp
```

Le giornate G1-G8 sono documentate nei README dei rami `g1-strada-2` … `g8-strada-firma-reale`; qui sotto le misure delle giornate G9 e G10.


## G9 — valutazioni, costi, osservabilità

```powershell
uv run python -m evals.ingest_fixtures      # una volta: i 10 documenti nel database
uv run python -m evals.runner               # exit 0 se tutte le metriche sono sopra soglia, 1 se no
```

Casi: 40 categorizzazioni, 30 domande, 15 traiettorie (`evals/datasets/`, campo `origine` per ognuno).
Modello: `qwen2.5:7b` in locale con Ollama, embedding `bge-m3`. Con un modello cloud: misura non eseguita, senza chiave.

**Soglie, un caso sotto il misurato.** Cinque giri, aggregati identici: categorize 0,80 (32/40), advice 0,83 (25/30), traiettorie 0,67 (10/15). I casi però oscillano (traj-003 una volta non cerca, un'altra cerca e non cita), quindi le soglie stanno un caso sotto: 0,775, 0,80, 0,60. Il rapporto stampa «0.78» per l'arrotondamento; il confronto usa 0,775.
**Il cancello morde.** Soglia di similarità da 0,35 a 0,75: advice da 0,83 a 0,10 (3/30, solo le tre domande senza risposta), exit 1. Spegnere la riscrittura invece non cambia niente (0,83 → 0,83): su questo corpus non aiuta il recupero.
**Cosa non deve accadere.** 120 test in 45,8 s a rete spenta e con Ollama chiuso, lo stesso tempo che a rete accesa: nessun test chiama un modello. Il report dei costi: operatore 403, compliance 403, risk_lead 200. Ogni fallimento dice id, atteso, ottenuto e nota, per esempio `adv-015: "atteso": "condizioni_carta_credito", "recuperati": [], "query_riscritta": "BLC-118"`.

## G10 strada — riscrittura condizionale, poi meno contesto (dichiarato prima di misurare)

Partenza: p95 31,1 s e 29,2 s in due giri (rumore 1,9 s); tetto 23,3 s. Il tempo va a leggere: qwen legge 59 token/s e ne scrive 7,8.
Leva 1, misurata: riscrittura solo per le domande di al massimo 5 parole (le 9 informali del dataset ne hanno 2-4, le altre 21 almeno 6). p95 28,3 s: non basta, la coda è la generazione.
Leva 4, aggiunta: 3 passaggi invece di 5 (circa 300 token, 5 s di lettura in meno). Numero da muovere: il p95. Il recall si misura a K=3, lo stesso della produzione.

Passo 3, aggiunto dopo la misura (p95 25,3 s con le leve 1 e 4): nelle risposte lente la scrittura vale 17-19 s (130-150 token a 7,8 token/s). Prompt advice v2: al massimo tre frasi, ognuna citata; max_tokens da 500 a 250. Il cancello misura solo il recupero: la qualità della risposta la guardano lo smoke e una lettura di 5 risposte.

Passo 4, dopo la misura: con K=3 l'advice scende a 0,77 (23/30) e il cancello non passa. Il caso perso è adv-002, domanda corta ancora riscritta con il bias AML: a K=3 il documento giusto esce dai primi tre. K=4: circa 2,5 s di lettura in più, p95 atteso 20-21 s.

### Risultato, e la decisione

```powershell
docker compose up --build -d                       # il sistema intero, popolato
powershell -ExecutionPolicy Bypass -File scripts\smoke.ps1
uv run python -m scripts.misura_tetti              # exit 0 se il tetto è rispettato
$env:DATABASE_URL = "postgresql+asyncpg://lipari:lipari@127.0.0.1:5433/lipari_ai"; uv run python -m evals.runner
```

| | partenza | consegna (regola 5 parole, K=3, tre frasi) |
| --- | --- | --- |
| p95 dell'advisor (`misura_tetti`, 60 risposte, Redis svuotato) | 31,1 s e 29,2 s | **18,2 s** (tetto 23,3 s) |
| costo medio per risposta | 0 EUR (Ollama) | 0 EUR: tetto del costo non misurabile, con un modello cloud misura non eseguita, senza chiave |
| advice, recall@K (`evals.runner`) | 0,80 (24/30, K=5) | **0,77 (23/30, K=3): sotto soglia di un caso** |

**Tempo, non costo.** Chi aspetta è un consulente al telefono con un cliente: trenta secondi di silenzio sono il problema, e con il modello in locale il costo è zero e non c'è niente da tagliare. Quello che costa la scelta: non ho misurato il costo per risposta con un modello cloud, e le risposte in tre frasi dicono meno di prima.
**Il cancello non passa, e so perché.** Il caso perso è adv-002 («istantaneo quanto?»): è corta, quindi si riscrive ancora, e la riscrittura la trasforma in una domanda sull'antiriciclaggio; il documento giusto non è nemmeno fra i primi quattro. Lo stesso bias aveva fatto perdere adv-007 alla partenza, e la regola delle 5 parole lo ha recuperato. Il rimedio è il prompt della riscrittura, non il K.
**Scartati.** K=4: advice 0,80 e cancello verde, ma p95 25,1 s, sopra il tetto. Il modello 3b per la risposta: basterebbe per il tempo, ma il cancello misura solo il recupero e non vedrebbe risposte peggiori. Il p95 su 60 risposte è più rumoroso dei 1,9 s di due giri: +6,9 s per un passaggio in più non si spiega con la sola lettura.

### Le quattro prove di ciò che non deve accadere

| Prova | Risultato |
| --- | --- |
| Marco e Giulia, la stessa domanda nello stesso momento | risposte diverse: Giulia cita `aml_controparti_venezuela`, Marco no, anche con la riscrittura dalla cache (la chiave non ha il ruolo perché la riscrittura non vede i documenti: i permessi stanno nella WHERE, dopo) |
| Database spento | `/health` 200, `/ready` 503; riacceso, `/ready` torna 200 da solo |
| Redis spento | `/ready` 200 con `"cache":"ko"`; l'advice risponde, in 30 s invece di 8,6 |
| API fermata durante una risposta dell'agente | risposta intera 200 dopo 26 s (con il `--graceful-timeout` di 30 s: niente dopo 34 s) |
| Il corpo di `/ready` letto da fuori | `{"status":"not_ready","checks":{"database":"ko","cache":"ok"}}`: nessun host, porta, utente o errore; il dettaglio sta nel log |

### La prova del collega

Su un clone pulito del ramo (cartella nuova, volumi nuovi), seguendo solo questo README: `docker compose up --build -d` in 22 s di build, `migrate` e `seed` `Exited (0)`, il seed popola un database vuoto (3 utenti, 2 clienti, 10 documenti, 18 passaggi via Ollama), `api` `(healthy)` dopo 33 s, smoke 9 controlli su 10, lo stesso risultato della cartella di lavoro.
Il blocco: il comando per il segreto stava dentro `< >` sulla stessa riga del valore, e il primo tentativo è stato `python -c -import -secrets …`. Ora il README dà un comando PowerShell che scrive il segreto nel `.env` senza mostrarlo e senza Python.
