"""Assigns one court per login of a booking, next to the other logins' courts where possible."""
from __future__ import annotations

from .config import COURTS, Booking
from .engine import Slot


class Group:
    """Hands out open courts, one per member. want: member index (into Booking.members)
    -> court handed out; those courts are excluded for the other members."""

    def __init__(self, size: int):
        self.want: dict[int, int] = {}
        self.size = size

    def chooser(self, idx: int):
        """Callable for Engine.choose that runs pick(idx, ...)."""
        return lambda open_by_len, booking, tried: self.pick(idx, open_by_len, booking, tried)

    def release(self, idx: int) -> None:
        """Forget member idx's court."""
        self.want.pop(idx, None)

    @staticmethod
    def _rank(booking: Booking) -> dict[int, int]:
        """Court -> rank, 0 = best: named courts in listed order, then the rest ascending."""
        named = [c for c in booking.courts if c != "any"]
        return {c: i for i, c in enumerate(named + [c for c in COURTS if c not in named])}

    @staticmethod
    def _runs(courts: list[int]) -> list[list[int]]:
        """Maximal blocks of consecutive court numbers, e.g. [2, 9, 10] -> [[2], [9, 10]]."""
        runs: list[list[int]] = []
        for c in sorted(courts):
            if runs and c == runs[-1][-1] + 1:
                runs[-1].append(c)
            else:
                runs.append([c])
        return runs

    def pick(self, idx: int, open_by_len: dict, booking: Booking, tried) -> Slot | None:
        """Slot for member idx from open_by_len (length -> {court: slot}), skipping tried
        (court, length) pairs and courts held by others; records the court in want.
        None if none left."""
        others = {c for i, c in self.want.items() if i != idx}
        rank = self._rank(booking)
        for L in booking.lengths:
            avail = {c: s for c, s in (open_by_len.get(L) or {}).items()
                     if (c, L) not in tried and c not in others}
            if not avail:
                continue
            if others:
                # prefer a court one number away from another member's court
                for c in sorted(avail, key=lambda c: rank[c]):
                    if any(abs(c - o) == 1 for o in others):
                        self.want[idx] = c
                        return avail[c]
            # else: the best block of k consecutive courts, k = members without a court
            # (this one included); if none, the k best-ranked courts
            k = self.size - len([i for i in self.want if i != idx])
            blocks = [run[i:i + k] for run in self._runs(sorted(avail))
                      for i in range(len(run) - k + 1)]
            best = min(blocks, key=lambda blk: sum(rank[c] for c in blk), default=None)
            if best is None:
                best = sorted(avail, key=lambda c: rank[c])[:k]
            c = min(best, key=lambda c: rank[c])
            self.want[idx] = c
            return avail[c]
        return None
