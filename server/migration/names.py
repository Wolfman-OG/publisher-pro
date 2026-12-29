"""Finding a customer, job or item from the name a report shows.

Reports may show a full name ('Errol Flynn Marina:Dock Repairs'), only the
last part, or the full name under a heading of their own ('Inventory' above
the items), so a name is tried whole and then by its last parts."""

from __future__ import annotations

from typing import Iterable, Optional, Union


class Resolver:
    def __init__(self, full_names: Iterable[str]):
        self.full = {n.lower(): n for n in full_names}
        self.by_leaf: dict[str, list[str]] = {}
        for n in self.full.values():
            self.by_leaf.setdefault(n.split(":")[-1].strip().lower(), []).append(n)

    def __call__(self, name: Union[str, list[str]]) -> Optional[str]:
        parts = name if isinstance(name, list) else str(name).split(":")
        parts = [p.strip() for p in parts if p and p.strip()]
        for i in range(len(parts)):
            hit = self.full.get(":".join(parts[i:]).lower())
            if hit:
                return hit
        if parts:
            cands = self.by_leaf.get(parts[-1].lower(), [])
            if len(cands) == 1:
                return cands[0]
        return None
