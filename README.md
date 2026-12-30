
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

## G9 strada — la categorizzazione chiede chi sei

```powershell
uv run pytest tests/test_g9_strada.py -v
```

Prima: `POST /api/ai/categorize` senza token rispondeva 200, e il registro scriveva il costo a nome di «-» (dal vivo: 3 chiamate su 3 a nome di «-», una anche con il token di Marco, che nessuno leggeva). Dopo: 1 su 1 a nome di `mbianchi`. Adesso: senza token o con un token falso 401, prima di chiamare il modello (0 richieste al finto, 0 righe nel registro); con il token, la riga porta lo username (`mbianchi`, `grossi`).
Il login sta sulla rotta (`dependencies=[Depends(get_current_user)]`) e non solo nel servizio: chi sostituisce il servizio, come fanno i finti dei test, non toglie il controllo. Il servizio riceve lo username dal costruttore, e il runner che lo chiama da codice resta «-».
Il numero: le chiamate pagate senza responsabile passano da tutte (ogni categorizzazione) a 0. Il tetto giornaliero limitava già la spesa, ma non diceva di chi era (OWASP LLM10, Unbounded Consumption).
