from dataclasses import dataclass
from math import dist, isfinite
import re
from unicodedata import normalize


LOT = re.compile(r"D[A-Z0-9]{1,15}")


def units(value, low=0, high=5000):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("invalid reel quantity")
    return value


def color(raw):
    if not isinstance(raw, list) or len(raw) != 3:
        raise ValueError("color needs three finite L*a*b* components")
    for value, bounds in zip(raw, ((0, 100), (-128, 127), (-128, 127))):
        if type(value) not in (int, float) or not bounds[0] <= value <= bounds[1] or not isfinite(value):
            raise ValueError("color component out of range")
    return tuple(raw)


def words(value):
    if not isinstance(value, str) or len(value) > 180:
        raise ValueError("short product description required")
    return set(re.findall(r"[^\W_]+", normalize("NFKC", value).casefold()))


@dataclass(frozen=True)
class Offer:
    key: str
    lot: str
    distance: float
    available: int
    revision: int

    @classmethod
    def parse(cls, row, target, taken):
        if not isinstance(row.get("lot"), str) or not LOT.fullmatch(row["lot"]):
            raise ValueError("invalid dye lot")
        amount = units(row.get("qty")) - taken
        if amount < 0:
            raise ValueError("open pulls exceed reel stock")
        return cls(row["id"], row["lot"], dist(color(row.get("color")), target), amount, units(row.get("revision"), 1))


def open_pulls(records):
    taken, invalid_lots = {}, set()
    for row in records:
        if row.get("kind") != "pull" or row.get("state") != "open":
            continue
        allocation = row.get("allocation")
        if not isinstance(allocation, dict) or not all(isinstance(key, str) and type(value) is int and value > 0
                                                     for key, value in allocation.items()):
            if isinstance(row.get("lot"), str):
                invalid_lots.add(row["lot"])
            continue
        for reel, amount in allocation.items():
            taken[reel] = taken.get(reel, 0) + amount
    return taken, invalid_lots
