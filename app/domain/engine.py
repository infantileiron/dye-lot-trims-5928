from collections import defaultdict
from itertools import combinations

from .colorways import Offer, color, open_pulls, units, words


def allocate(offers, quantity, max_reels):
    close = sorted(offers, key=lambda offer: (offer.distance, -offer.available, offer.key))[:12]
    best, result = None, None
    for size in range(1, min(max_reels, len(close)) + 1):
        for group in combinations(close, size):
            outcome, remaining, exposure = [], quantity, 0.0
            for offer in group:
                if remaining == 0:
                    break
                pulled = min(remaining, offer.available)
                outcome.append({"reel": offer.key, "quantity": pulled, "revision": offer.revision})
                remaining -= pulled
                exposure += offer.distance * pulled
            if remaining:
                continue
            rank = (exposure / quantity, len(outcome), tuple(entry["reel"] for entry in outcome))
            if best is None or rank < best:
                best, result = rank, outcome
    return best, result


def evaluate(query, records, policy, context):
    if not {"channel", "hand", "color", "quantity"} <= query.keys():
        return {"items": [], "status": "need_zipper_measurements"}
    if query["channel"] not in policy["channels"] or query["hand"] not in ("left", "right"):
        raise ValueError("unknown zipper channel or opening hand")
    target, qty, terms = color(query["color"]), units(query["quantity"], 1), words(query.get("text", ""))
    taken, bad_lots = open_pulls(records)
    lots = defaultdict(list)
    quarantine = 0
    for row in records:
        if row.get("kind") != "reel" or row.get("state") != "clear" or row.get("channel") != query["channel"] or row.get("hand") != query["hand"]:
            continue
        try:
            if not isinstance(row.get("lot"), str) or row["lot"] in bad_lots:
                raise ValueError("invalid dye lot reservation data")
            if terms and not terms <= words(row.get("name")):
                continue
            offer = Offer.parse(row, target, taken.get(row["id"], 0))
            if offer.available and offer.distance <= policy["max_delta"]:
                lots[offer.lot].append(offer)
        except ValueError:
            quarantine += 1
    choices = []
    for lot, offers in lots.items():
        rank, ribbon = allocate(offers, qty, policy["allocation_reels_max"])
        if ribbon:
            choices.append((rank, lot, {"id": ribbon[0]["reel"], "lot": lot, "take": ribbon,
                                        "delta_e": round(rank[0], 4), "quantity": qty}))
    return {"items": [item for _, _, item in sorted(choices)], "quarantined": quarantine,
            "status": "available" if choices else "no_single_lot"}
