"""Champion catalogue: names, roles, and pro-play pick/ban counts."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

ROLES = ("top", "jungle", "mid", "adc", "support")
_DATA = Path(__file__).parent / "data"


@dataclass(frozen=True)
class Champion:
    name: str
    role: str
    secondary_role: str | None
    picks: int
    bans: int

    @property
    def presence(self) -> int:
        return self.picks + self.bans

    def plays(self, role: str) -> bool:
        return role in (self.role, self.secondary_role)


class ChampionCatalog:
    def __init__(self, champions: list[Champion]):
        self._by_name = {c.name: c for c in champions}
        self.champions = champions

    @classmethod
    def load(cls, path: Path | None = None) -> "ChampionCatalog":
        raw = json.loads((path or _DATA / "champions.json").read_text(encoding="utf-8"))
        return cls([Champion(name=c["name"], role=c["role"],
                             secondary_role=c["secondary_role"],
                             picks=c["picks"], bans=c["bans"])
                    for c in raw["champions"]])

    def __contains__(self, name: str) -> bool:
        return name in self._by_name

    def __len__(self) -> int:
        return len(self.champions)

    def get(self, name: str) -> Champion:
        return self._by_name[name]

    def names(self) -> list[str]:
        return [c.name for c in self.champions]

    def by_role(self, role: str, include_secondary: bool = True) -> list[Champion]:
        out = [c for c in self.champions
               if c.role == role or (include_secondary and c.secondary_role == role)]
        return sorted(out, key=lambda c: -c.picks)

    def role_pool_sizes(self) -> dict[str, int]:
        return {role: len(self.by_role(role, include_secondary=False)) for role in ROLES}
