

## G8 — Fermarsi, decidere, riprendere; il supervisor; il server MCP

Sopra `SOGLIA_APPROVAZIONE_EUR` (5.000 euro), o senza importo, la segnalazione non parte: il run si ferma con `stopped_by="awaiting_approval"`, e lo stato completo va in `agent_runs`. Approva un ruolo (`compliance_lead`, `risk_lead`), mai chi ha chiesto (403); la decisione è un UPDATE condizionato, quindi un doppio clic dà 200 e 409. `/api/ai/supervisor` divide la domanda fra due specialisti senza il tool che scrive. `liparibank_mcp/server.py` espone tre tool in lettura via MCP, con l'identità da un JWT verificato a ogni chiamata.

```powershell
uv add "fastmcp==4.0.10"
uv run alembic upgrade head                        # crea agent_runs
uv run pytest tests/unit -q                        # il riavvio da un altro processo compreso
```

**La prova del riavvio, dal vivo** (qwen2.5:7b, run `ed414153`): richiesta sopra soglia, sospesa, 0 righe in `compliance_alerts`; spenti uvicorn e il container, riaccesi; Marco approva la sua richiesta: 403; Giulia approva: il run riprende al passo 2 e la segnalazione compare (1 riga); seconda approvazione: 409.

## Strada — Si firma solo ciò che può succedere

Idea mia, dichiarata prima di cominciare. Nel cancello il loop decide se chiedere l'approvazione sugli argomenti validati, ma prima del muro, che sta dentro il tool. Dal vivo, con «apri una segnalazione sul conto principale del cliente C-10234», qwen2.5:7b ha chiesto la segnalazione al primo passo su un IBAN inventato (`IT60SAGL…`): Giulia l'ha firmata, il tool l'ha rifiutata, e il run risultava `done` con una firma «approvata» su un'azione mai avvenuta.

**Cosa fa:**
- Il `Tool` ha un campo `fattibile`: per la segnalazione è lo stesso muro del tool (`of_user`), senza scrivere. Prima di sospendere, il loop scarta le azioni non fattibili: partono come le altre e il tool le rifiuta; nel log `approvazione_non_chiesta`. Non è un controllo di sicurezza: il muro resta nel tool e nel servizio, al momento di scrivere.
- Alla ripresa, accanto all'ultima firma in `decisions`, c'è `risultato`: `eseguita` con la ricevuta della pratica, oppure `non eseguita`. Si registra prima di richiamare il modello.

**Provarla:**
```powershell
uv run pytest tests/unit/test_g8_strada.py -v
```

**Dal vivo, dopo la strada:** lo stesso IBAN inventato → `stopped_by: "model"`, nessun run in `agent_runs`, nessuna firma possibile. Il conto vero da 27.000 → sospeso, approvato da Giulia, `risultato: [{"esito": "eseguita", "ricevuta": "Segnalazione 08db39f8… aperta…"}]`, segnalazioni da 1 a 2.

**Il test che dimostra la proprietà:** `test_si_firma_solo_cio_che_puo_succedere_e_la_firma_dice_se_e_successo`. L'IBAN inventato e il conto di Anna Greco non producono nessun run in attesa e nessuna segnalazione; un'approvazione su un conto valido registra «eseguita»; se il cliente passa a un altro portafoglio fra la sospensione e la firma, «non eseguita», e le segnalazioni restano una. Cade togliendo il filtro (`'awaiting_approval' == 'model'`) e togliendo la registrazione dell'esito (`KeyError: 'risultato'`).

Un test del Blueprint è cambiato: in `test_chi_chiede_non_approva` lverdi chiedeva una segnalazione su un conto di Marco, che il tool avrebbe rifiutato, e il run si fermava lo stesso. Ora il cliente passa a lverdi prima della richiesta.

**Tre righe sul disegno:**
1. Scelto: il muro del tool, rifatto senza scrivere prima di sospendere, e l'esito dell'azione accanto alla firma: chi approva vede solo azioni che possono succedere, e l'audit dice se sono successe.
2. Scartato: lasciare il controllo solo all'esecuzione (la firma su un IBAN inventato è avvenuta dal vivo), e spostare il muro fuori dal tool (il controllo prima della firma è un'anticipazione, non una sostituzione: fra firma ed esecuzione il portafoglio può cambiare).
3. Come lo so: dal vivo la stessa richiesta con l'IBAN inventato è passata da «firmata da Giulia, non eseguita, run `done`» a «nessuna firma chiesta», e il test cade togliendo l'una o l'altra metà.

## La decisione: quanta parte del lavoro vive nel database

1. Tutta la conversazione, come il cancello: riprendere vuol dire rimettere in piedi una lista identica all'originale, mentre ricostruirla dal solo punto di arresto vorrebbe dire rifare le letture e ottenere una conversazione diversa (un saldo cambiato, un documento nuovo).
2. Il contenuto riservato (saldi, IBAN, passaggi di documenti visibili al ruolo di chi ha chiesto) non esce da `GET /api/ai/agent/{run_id}`, che restituisce descrizione e firme; e a run chiuso `chiudi` svuota `messages` e `pending_calls`: restano solo descrizione e firme.
3. Il numero: i run sospesi di oggi pesano circa 1,2 KB (3 messaggi, fermi al primo passo); il run chiuso con la strada ha 0 messaggi, i due chiusi prima ne hanno ancora 3.

## Revisione del codice scritto con l'AI

Vedi [`docs/ai-review/G8.md`](docs/ai-review/G8.md).
