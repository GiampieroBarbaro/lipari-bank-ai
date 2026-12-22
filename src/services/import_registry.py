# src/services/import_registry.py — lo stesso file caricato due volte non si conta due volte
#
# «Lo stesso file» qui vuol dire due cose, controllate entrambe:
#   1. la stessa Idempotency-Key dichiarata dal chiamante (come nei sistemi di pagamento): è la
#      sua dichiarazione che si tratta dello stesso caricamento, per esempio un nuovo tentativo
#      dopo un timeout. Stessa chiave con un contenuto diverso è un conflitto, non un replay;
#   2. lo stesso contenuto, byte per byte (impronta SHA-256), anche senza chiave e con un
#      altro nome: è la rete per chi carica di nuovo il file della mattina senza saperlo.
# Il nome del file non conta: ogni mattina si chiama «estratto.csv», e lo stesso contenuto
# rinominato resterebbe un doppione.
#
# Per ora in memoria, come chiede la giornata: un processo, e si azzera al riavvio.
import hashlib
from collections import OrderedDict
from dataclasses import dataclass

from src.exceptions import IdempotencyConflictError
from src.services.movement_import import importa_csv
from src.types.movements import ImportResult

CAPIENZA = 1000  # file ricordati: oltre, si dimentica il più vecchio (la memoria non cresce)


@dataclass(frozen=True)
class Esito:
    risultato: ImportResult
    ripetuto: bool  # True: il file era già stato importato, e non si è contato niente di nuovo


class RegistroImport:
    def __init__(self, capienza: int = CAPIENZA) -> None:
        self._capienza = capienza
        self._per_impronta: OrderedDict[str, ImportResult] = OrderedDict()
        self._per_chiave: OrderedDict[str, str] = OrderedDict()  # chiave -> impronta del file
        self.righe_importate = 0  # il «conto»: quante righe sono entrate davvero

    def importa(self, contenuto: bytes, chiave: str | None = None) -> Esito:
        impronta = hashlib.sha256(contenuto).hexdigest()

        if chiave is not None and chiave in self._per_chiave:
            if self._per_chiave[chiave] != impronta:
                raise IdempotencyConflictError()
        visto = self._per_impronta.get(impronta)
        if visto is not None:
            self._per_impronta.move_to_end(impronta)
            self._ricorda_chiave(chiave, impronta)
            return Esito(visto, ripetuto=True)

        # Un file che non va (vuoto, non CSV) solleva qui e non si ricorda: non è entrato niente.
        # Fra il controllo e la registrazione non c'è nessun await: due richieste uguali nello
        # stesso processo non possono passare entrambe.
        risultato = importa_csv(contenuto)
        self._per_impronta[impronta] = risultato
        self._ricorda_chiave(chiave, impronta)
        self.righe_importate += risultato.imported_count
        while len(self._per_impronta) > self._capienza:
            self._per_impronta.popitem(last=False)
        return Esito(risultato, ripetuto=False)

    def _ricorda_chiave(self, chiave: str | None, impronta: str) -> None:
        if chiave is None:
            return
        self._per_chiave[chiave] = impronta
        self._per_chiave.move_to_end(chiave)
        while len(self._per_chiave) > self._capienza:
            self._per_chiave.popitem(last=False)


registro = RegistroImport()


def get_registro() -> RegistroImport:
    """La dipendenza dell'endpoint: nei test si sostituisce con un registro vuoto."""
    return registro
