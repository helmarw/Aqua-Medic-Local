"""A staged edit for one slot, shared by a channel's configuration entities."""

from dataclasses import dataclass
from datetime import time

from .protocol import DoseSlot, DosingProgram


@dataclass(frozen=True)
class ScheduleDraft:
    slot: int = 1
    at: time | None = None
    amount_ml: int | None = None

    def effective(self, program: DosingProgram) -> DoseSlot:
        stored = next((entry for entry in program.slots if entry.slot == self.slot), None)
        at = self.at
        if at is None:
            at = time(stored.hour, stored.minute) if stored is not None else time()
        amount_ml = self.amount_ml
        if amount_ml is None:
            amount_ml = stored.amount_ml if stored is not None else 0
        return DoseSlot(at.hour, at.minute, amount_ml, self.slot)
