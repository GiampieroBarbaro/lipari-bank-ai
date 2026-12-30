# scripts/smoke.ps1 — lo smoke test di scripts/smoke.sh, per PowerShell su Windows.
# Le stesse sette prove, che attraversano il sistema dall'esterno. Si lancia dopo
# `docker compose up --build -d`:   powershell -ExecutionPolicy Bypass -File scripts\smoke.ps1
# Con il modello locale (Ollama) il costo è zero: la prova 6 controlla che Lucia legga il
# rapporto e che ci sia il modello, non che il totale sia sopra zero.
# A differenza di smoke.sh non si ferma al primo NO: le prove sono indipendenti, e sapere quali
# altre passano dice di più che fermarsi alla prima. Esce con 1 se ce n'è almeno una.
$ErrorActionPreference = "Stop"
$script:falliti = @()
$Base = if ($env:BASE) { $env:BASE } else { "http://localhost:8000" }
function Ok($t) { Write-Host "  ok  $t" }
function No($t) { Write-Host "  NO  $t"; $script:falliti += $t }
function Codice($url, $tok) {
  $h = @{}; if ($tok) { $h.Authorization = "Bearer $tok" }
  try { (Invoke-WebRequest $url -Headers $h -UseBasicParsing).StatusCode }
  catch { [int]$_.Exception.Response.StatusCode }
}
function Token($u) {
  (Invoke-RestMethod "$Base/api/auth/login" -Method Post -ContentType "application/x-www-form-urlencoded" `
     -Body @{ username = $u; password = "bootcamp" }).access_token
}
function Chiedi($tok, $percorso, $corpo) {
  $json = [Text.Encoding]::UTF8.GetBytes(($corpo | ConvertTo-Json -Compress))
  $r = Invoke-WebRequest "$Base$percorso" -Method Post -ContentType "application/json; charset=utf-8" `
     -Headers @{ Authorization = "Bearer $tok" } -Body $json -UseBasicParsing
  [Text.Encoding]::UTF8.GetString($r.RawContentStream.ToArray()) | ConvertFrom-Json
}

# 0. le due sonde: vivo e pronto
if ((Codice "$Base/health") -eq 200) { Ok "vivo" } else { No "vivo" }
if ((Invoke-RestMethod "$Base/ready").status -eq "ready") { Ok "pronto" } else { No "pronto" }

# 1. Marco, Giulia e Lucia entrano
$M = Token "mbianchi"; $G = Token "grossi"; $L = Token "lverdi"
Ok "login di tre ruoli"

# 2. Marco chiede come chiede davvero: risposta, citazione, riscrittura
$a = Chiedi $M "/api/ai/advice" @{ question = "ven ok?" }
if ($a.citations.Count -gt 0 -and $a.rewritten_query) { Ok "advice di Marco: citazione e riscrittura" }
else { No "advice di Marco: citazioni $($a.citations.Count), riscritta '$($a.rewritten_query)'" }

# 3. la risposta sta solo nel documento riservato: Giulia lo cita, Marco no
$q = @{ question = "Cosa non si comunica al cliente sulle istruttorie in corso?" }
$docG = (Chiedi $G "/api/ai/advice" $q).citations.document_id
$docM = (Chiedi $M "/api/ai/advice" $q).citations.document_id
if ($docG -contains "aml_controparti_venezuela") { Ok "Giulia vede l'istruttoria" } else { No "Giulia: $docG" }
if ($docM -contains "aml_controparti_venezuela") { No "Marco vede l'istruttoria" } else { Ok "Marco no" }

# 4. l'agente fa più di un passo, sul cliente del portafoglio di Marco
$run = Chiedi $M "/api/ai/agent" @{ message = "il cliente C-10234 vuole fare un bonifico di 25.000 verso il Venezuela dal conto principale: posso procedere?" }
$attesi = @("find_customer_accounts", "get_account_balance")
$manca = $attesi | Where-Object { $run.tool_calls -notcontains $_ }
if ($run.steps -ge 3 -and -not $manca -and $run.stopped_by -eq "model") { Ok "agente: $($run.tool_calls -join ',')" }
else { No "agente: passi $($run.steps), tool $($run.tool_calls -join ','), fermata $($run.stopped_by)" }

# 5. la stessa domanda, la seconda volta: la riscrittura arriva dalla cache
Chiedi $M "/api/ai/advice" @{ question = "ven ok?" } | Out-Null
$log = docker compose logs api --since 5m 2>$null
if ($log | Select-String '"cache_hit": true' -Quiet) { Ok "riscrittura dalla cache" } else { No "nessun cache_hit nei log" }

# 6. il costo c'è, e Marco non lo vede
$dal = (Get-Date).ToUniversalTime().ToString("yyyy-MM-dd")  # il giorno del rapporto è UTC
if ((Codice "$Base/api/admin/cost-report?dal=$dal" $M) -eq 403) { Ok "Marco non vede i costi" } else { No "Marco vede i costi" }
$rep = Invoke-RestMethod "$Base/api/admin/cost-report?dal=$dal" -Headers @{ Authorization = "Bearer $L" }
if ($rep.per_modello.Count -gt 0) { Ok "Lucia vede i costi ($($rep.per_modello.chiave -join ', '), EUR $($rep.totale_eur))" }
else { No "rapporto di Lucia vuoto" }

if ($script:falliti.Count) { Write-Host "smoke: $($script:falliti.Count) prove fallite"; exit 1 }
Write-Host "smoke: tutto a posto"
