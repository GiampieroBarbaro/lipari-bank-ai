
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

## G11 — Il grafo delle segnalazioni

Le domande che attraversano più documenti («quali clienti hanno bonifici verso Delta Trading Ltd?») passano da un grafo su Postgres: nodi `Tipo:codice` o `Tipo:nome normalizzato`, archi con la frase che li afferma e il livello di visibilità del documento. Il filtro sui permessi sta dentro la ricorsione, sugli archi: un arco che il ruolo non vede non si attraversa.

```powershell
uv run python -m evals.ingest_fixtures          # 14 documenti
uv run python -m scripts.estrai_grafo           # 4 passaggi, 14 archi, 1 caso in coda
uv run python -m scripts.revisione_grafo        # la coda delle unioni da decidere
uv run python -m scripts.confronta_grafo        # RAG contro grafo, sulle 6 domande
uv run python -m scripts.confronta_grafo --ruolo operator
```

### La coda di revisione: le decisioni

| Caso | Somiglianza | Decisione | Perché |
|---|---|---|---|
| `Controparte:delta trading limited` ~ `Controparte:delta trading ltd` | 0,89 | **unite** | «Ltd» è l'abbreviazione di «Limited», la stessa forma giuridica, e la circolare 7/2026 elenca una sola Delta Trading. Senza un codice (partita IVA, LEI) l'unione si basa sul nome: in un caso vero la Compliance verificherebbe il registro delle imprese prima di unire. |

Inversiones Caribe SA e Inversiones Caribe S.A. non sono passate dalla coda: la forma normalizzata le rende uguali, ed è una regola meccanica, quindi si applica da sola.

### Nodo o attributo

L'importo del bonifico è un attributo dell'arco VERSO: nessuna delle sei domande parte da un importo o lo attraversa, serve solo leggerlo all'arrivo, e oggi resta nella citazione dell'arco.
Il paese della controparte resta fuori dal grafo: diventerebbe un nodo solo con una domanda come «quali segnalazioni vanno verso controparti di Panama?», che attraversa il paese; le nostre domande partono da operatori, clienti, controparti e circolare.
Operatore, Conto, Cliente e Controparte sono nodi perché ognuna delle sei domande ne attraversa almeno uno: mia-3 ne attraversa tre (cliente → conto → segnalazione → operatore).

### Le misure

Il runner del golden dataset, prima dei documenti nuovi: categorize 0,80, advice 0,83, traiettorie 0,67, cancello passato. Il grafo non tocca quei percorsi.

Il confronto sulle 6 domande (3 del corso, 3 scritte da me, `"origine": "bozza AI, rivista"`), risposte attese trovate:

| | RAG | grafo |
|---|---|---|
| compliance_lead, cancello | 6/9 | 5/9 |
| operator, cancello | 0/9 | 1/9 (mia-2: un «2» indovinato con 0 archi) |

Le domande che il grafo sbaglia hanno due cause, tutte e due nell'estrazione di qwen 7b: nella S-2026-014 manca l'arco VERSO Delta Trading Ltd (Paolo Ferri non si raggiunge), e le tre controparti della circolare sono state tipizzate «Cliente», quindi sono nodi diversi da quelli delle segnalazioni. La citazione c'è, ed è per questo che il controllo `verificabili` non le scarta: nessuno controlla il tipo degli estremi.

Idempotenza: rieseguire l'estrazione su 174 archi dà «0 passaggi» e 174 archi. Cambiare l'operatore della S-2026-139 rilegge un solo passaggio, e i conteggi passano da 28/15 a 29/14: il testo vecchio non lascia archi.

Costo: EUR 0 con Ollama in locale (misura in euro sul cloud non eseguita, senza chiave). Il tempo sì: 40 segnalazioni in circa 65 minuti su CPU, 1,6 minuti l'una, quindi 5.000 segnalazioni sono circa 135 ore, quasi sei giorni di una macchina. La leva è la strada 1, più passaggi per chiamata: su testi di quattro righe il prompt e lo schema pesano più del testo.

