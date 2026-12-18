# src/sviluppo.py — i valori che vanno bene solo sulla macchina di uno sviluppatore.
# Nessun import da src.config: conftest.py lo importa prima che la configurazione si validi.

SEGRETO_DEI_TEST = "segreto-dei-test-lungo-almeno-trentadue-caratteri"

# segreti che non devono mai firmare un token in produzione
SEGRETI_DI_SVILUPPO = frozenset({SEGRETO_DEI_TEST})
