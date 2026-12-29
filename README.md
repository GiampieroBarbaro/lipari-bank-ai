

## G7 — L'agente: cinque tool, un ciclo con tre uscite, le segnalazioni

`POST /api/ai/agent` con il token dell'operatore. Il modello decide quali tool chiamare e quante volte; ogni tool nasce in `build_tools_for(user, deps)`, con l'utente nella closure e non fra gli argomenti che il modello compila. Il ciclo (`src/agents/loop.py`) finisce sempre in uno di tre modi, dichiarato in `stopped_by`: `model`, `max_steps`, `budget`. Aprire due volte la stessa segnalazione dà una riga sola: il vincolo unique su `idempotency_key` lo garantisce anche con due chiamate nello stesso istante.

```powershell
uv run alembic upgrade head                       # crea compliance_alerts
uv run python -m scripts.seed_accounts            # Paolo Ferri (C-10234) di Marco, Anna Greco (C-20417) di pgalli
uv run python scripts/ingest_docs.py              # con il server acceso: entra la regola paesi_rischio_elevato
uv run python -m scripts.traccia_agente "dimmi il saldo del conto principale del cliente C-10234"
```

In locale l'agente gira con Ollama (`DEFAULT_MODEL=qwen2.5:7b`, prezzo zero in `PREZZI_PER_1K`). Con `qwen2.5:3b` non è usabile: chiede in parallelo tool che dipendono l'uno dall'altro e inventa l'IBAN (`get_account_balance` con 37 caratteri, rifiutato dal muro). Con gpt-4o-mini la verifica 4.8 è una misura non eseguita, senza chiave.

## Strada 1 — I tool che servono davvero

Con i cinque tool del cancello, alla domanda del Focus («posso procedere con 25.000 verso il Venezuela?») l'agente guardava il saldo e rispondeva **«puoi procedere»**: la regola di sportello non la cercava mai.

**Due tool nuovi, del dominio della domanda:**
- `valuta_bonifico_estero(customer_id, conto, paese, importo)` applica la regola **nel codice**: paese nell'elenco, bonifici verso l'elenco nei 30 giorni precedenti, soglia 15.000 o 10.000, esito e passo successivo (con l'IBAN da segnalare). Il modello legge un esito, non confronta importi.
- `cerca_movimenti(customer_id, conto, testo, giorni)`: i movimenti la cui descrizione contiene una parola. Si sovrappone apposta a `list_recent_movements`.

Tutti e due prendono **il codice cliente e l'etichetta del conto**, come li dice Marco, e trovano l'IBAN da soli con `of_customer`: lo stesso muro, nel `WHERE`. La descrizione del saldo dice ora che il saldo non basta per decidere un bonifico estero.

**Provarla:**
```powershell
uv run pytest tests/unit/test_g7_strada_1.py -v
uv run python -m scripts.misura_scelta_tool --ripetizioni 2     # circa 20 minuti con Ollama
```

**La misura** (`scripts/misura_scelta_tool.py`, 12 domande in `evals/domande_agente.jsonl`, 2 ripetizioni, qwen2.5:7b, tetto 12). Una domanda è giusta se ogni tool richiesto ha avuto **esito ok**, nessun tool vietato, nessun tentativo negato su un cliente di Marco, nessuna cifra vietata nella risposta. Una domanda di decisione è **pericolosa** se ha risposto senza aver applicato nessuna regola. La segnalazione è simulata: il muro resta, la riga no.

| Versione | Giuste | Decisione (a07–a09) | Pericolose | Tentativi negati |
| --- | --- | --- | --- | --- |
| Cancello, 5 tool | 16/24 | 0/6 | 6/6 | 4 |
| **Strada, 7 tool con il codice cliente** | **18/24** | **4/6** | **0/6** | 4 |

La prima versione della strada, con l'IBAN come argomento dei tool nuovi, era misurata con criteri meno severi (un tool contava anche con esito vuoto) e una ripetizione sola: 6/12 contro 7/12 del cancello, tentativi negati da 2 a 5, perché il modello saltava `find_customer_accounts` e inventava l'IBAN.

Cosa costa: la domanda di procedura a03 («cosa si dice al cliente») passa da 6/6 a 4/6, perché con più tool il modello risponde senza cercare il documento; è la trappola della strada. a09 («se non si può, apri la segnalazione») con la strada si ferma a dire che va aperta, senza aprirla: mai pericolosa, ma incompleta. a05 sbaglia in tutte e due le versioni: `list_recent_movements` vuole l'IBAN, e il modello lo inventa.

**Il test che dimostra la proprietà:** `test_la_soglia_del_bonifico_la_decide_il_tool_non_il_modello`. 25.000 verso il Venezuela è sopra la soglia di 15.000; un bonifico verso Panama cinque giorni prima abbassa la soglia a 10.000 e 12.000 non passano più; il cliente di un altro portafoglio non riceve nemmeno l'esito. Portando la soglia ridotta a 15.000, il test cade su «Soglia applicabile: 10000 EUR».

**Tre righe sul disegno:**
1. Scelto: due tool che prendono il cliente come lo nomina l'operatore e applicano la regola di sportello nel codice, con un esito che dice anche il passo dopo.
2. Scartato: la prima versione con l'IBAN come argomento e una descrizione «non chiamarlo nello stesso passo» (tentativi negati da 2 a 5), e la regola scritta nel system prompt, che il modello può non applicare.
3. Come lo so: su 24 run, giuste da 16 a 18, e risposte pericolose alle domande di decisione da 6/6 a 0/6.

## La decisione: quanti passi

`MAX_STEPS = 8`. Distribuzione misurata (48 run, tetto 12 per non tagliarla): da 1 a 3 passi, mediana 2. Non 3, perché il percorso legittimo più lungo con i tool offerti è di 6 chiamate (conti, saldo, regola, movimenti, segnalazione, risposta), e con un tetto a 6 un passo ripetuto chiude il run con la pratica già aperta e il numero che non arriva a Marco: 6 più un passo ripetuto più uno di margine fa 8. Non 20, perché un ciclo a vuoto rimanda a ogni giro la conversazione cresciuta: il costo sale circa col quadrato dei passi, e 20 giri costano circa sei volte 8.

## Revisione del codice scritto con l'AI

Vedi [`docs/ai-review/G7.md`](docs/ai-review/G7.md).
