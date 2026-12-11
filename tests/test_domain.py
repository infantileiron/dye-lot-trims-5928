from unittest import TestCase

from app.domain.contracts import DEMOS, MAIN, POLICY, RECORDS
from app.domain.engine import allocate, evaluate
from app.domain.colorways import Offer
from app.domain.workflow import apply


ACTOR = {"actor": "dye-check", "role": "publisher", "generation": 1}
LOCK = {"lot": "D9", "reason": "Dye migration on retained sample"}


def update(changes):
    merged = {row["id"]: row for row in RECORDS}
    merged.update({row["id"]: row for row in changes})
    return list(merged.values())


class TrimTests(TestCase):
    def test_seed(self):
        for query, expected in DEMOS:
            self.assertEqual(next((row["id"] for row in evaluate(query, RECORDS, POLICY, ACTOR)["items"]), None), expected)

    def test_quantity_combines_reels_only_within_same_lot(self):
        result = evaluate(MAIN, RECORDS, POLICY, ACTOR)["items"][0]
        self.assertEqual([part["quantity"] for part in result["take"]], [12, 8])
        self.assertEqual(result["lot"], "D9")

    def test_allocator_chooses_fewer_reels_on_equal_color_cost(self):
        offers = [Offer("a", "D1", 1.1, 5, 1), Offer("b", "D1", 1.1, 4, 1), Offer("c", "D1", 1.1, 8, 1)]
        _, result = allocate(offers, 8, 3)
        self.assertEqual([row["reel"] for row in result], ["c"])

    def test_lock_withdraws_reels_and_reopens_ticket_review(self):
        result = apply("lock_dye_lot", LOCK, RECORDS, POLICY, ACTOR)
        self.assertEqual(result["response"]["affected_pulls"], ["PK-091"])
        self.assertEqual(evaluate(MAIN, update(result["changes"]), POLICY, ACTOR)["items"][0]["lot"], "D8")

    def test_booking_rechecks_snapshot_and_changes_availability(self):
        allocation = evaluate(MAIN, RECORDS, POLICY, ACTOR)["items"][0]["take"]
        payload = {"query": MAIN, "id": "PK-092", "lot": "D9", "take": allocation}
        booked = apply("book_pull", payload, RECORDS, POLICY, ACTOR)
        with self.assertRaisesRegex(ValueError, "allocation changed"):
            apply("book_pull", {**payload, "id": "PK-093"}, update(booked["changes"]), POLICY, ACTOR)

    def test_corrupt_reservation_quarantines_dye_lot(self):
        result = evaluate(MAIN, update([{**RECORDS[-1], "allocation": {"RL-411": "two"}}]), POLICY, ACTOR)
        self.assertEqual(result["quarantined"], 2)
        self.assertEqual(result["items"][0]["lot"], "D8")

    def test_nonfinite_color_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "color component"):
            evaluate({**MAIN, "color": [48, float("inf"), -11]}, RECORDS, POLICY, ACTOR)

    def test_nearby_metal_track_never_substitutes_coil_track(self):
        result = evaluate({**MAIN, "channel": "5M"}, RECORDS, POLICY, ACTOR)
        self.assertFalse(result["items"])

    def test_permission_required_for_quality_lock(self):
        with self.assertRaisesRegex(ValueError, "publisher"):
            apply("lock_dye_lot", LOCK, RECORDS, POLICY, {**ACTOR, "role": "editor"})
