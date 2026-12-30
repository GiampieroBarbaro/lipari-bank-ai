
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
