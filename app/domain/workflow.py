import re

from .colorways import LOT
from .engine import evaluate


def book(payload, records, policy, context):
    request, ticket = payload.get("query"), payload.get("id")
    if not isinstance(request, dict) or not isinstance(ticket, str) or not re.fullmatch(r"PK-[0-9]{3,10}", ticket):
        raise ValueError("provide a ticket and measurements")
    if any(row["id"] == ticket for row in records):
        raise ValueError("pull ticket already exists")
    report = evaluate(request, records, policy, context)
    choice = next((item for item in report["items"] if item["lot"] == payload.get("lot")), None)
    if not choice or choice["take"] != payload.get("take"):
        raise ValueError("current reel allocation changed; rerun compatibility")
    row = {"id": ticket, "kind": "pull", "state": "open", "lot": choice["lot"], "revision": 1,
           "allocation": {part["reel"]: part["quantity"] for part in choice["take"]},
           "actor": context["actor"], "reserved_generation": context["generation"] + 1}
    return {"changes": [row], "response": {"id": ticket, "lot": row["lot"], "take": choice["take"]}}


def apply(command, payload, records, policy, context):
    if command == "book_pull":
        return book(payload, records, policy, context)
    lot, reason = payload.get("lot"), payload.get("reason")
    if command != "lock_dye_lot" or context["role"] != "publisher":
        raise ValueError("textile quality publisher required")
    if not isinstance(lot, str) or not LOT.fullmatch(lot) or not isinstance(reason, str) or not 8 <= len(reason.strip()) <= 240:
        raise ValueError("dye lot and quality note required")
    reels = [row for row in records if row.get("kind") == "reel" and row.get("lot") == lot and row.get("state") == "clear"]
    if not reels:
        raise ValueError("no released supply remains in that lot")
    tickets = [row for row in records if row.get("kind") == "pull" and row.get("lot") == lot and row.get("state") == "open"]
    changes = [{**row, "state": "locked" if row["kind"] == "reel" else "review", "revision": row["revision"] + 1,
                "quality_note": reason.strip(), "changed_generation": context["generation"] + 1} for row in (*reels, *tickets)]
    return {"changes": changes, "response": {"lot": lot, "reels": sorted(row["id"] for row in reels),
                                             "affected_pulls": sorted(row["id"] for row in tickets)}}
