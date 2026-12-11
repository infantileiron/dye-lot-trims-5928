import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from app import releases
from app.access import Actor
from app.domain.contracts import POLICY
from app.inventory import ingest
from app.policies import stage
from app.service import CatalogService

REEL = {"kind": "reel", "channel": "5C", "hand": "left", "color": [48, -3, -11],
        "state": "clear", "lot": "D9", "revision": 1, "name": "Slate zipper pull"}


def reel(key, qty):
    return {"id": key, "sequence": 1, "record": {"id": key, "qty": qty, **REEL}}


class TagBookCase(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.service = CatalogService(Path(folder.name) / "catalog.db")
        self.staff = Actor("tag-desk", "publisher")

    def morning(self, count):
        """Publish a morning catalog of ``count`` old reels, each holding 20."""
        with self.service.store.transaction(write=True) as db:
            ingest(db, [reel(f"OLD-{index:04d}", 20) for index in range(count)])
            revision = stage(db, POLICY, "morning")["revision"]
            return releases.publish(db, revision, 0, "morning")["generation"]

    def edit(self, action, body, key):
        return self.service.edit(self.staff, action, body, key)

    def active_revision(self):
        with self.service.store.transaction() as db:
            return releases.active(db)["revision"]

    def afternoon(self, count, generation):
        """Draft ``count`` new reels and top the old reels up to 40, then publish."""
        events = []
        for index in range(count):
            events.append(reel(f"NEW-{index:04d}", 20))
            events.append({"id": f"OLD-{index:04d}", "sequence": 2,
                           "record": {"id": f"OLD-{index:04d}", "qty": 40, **REEL}})
        self.edit("ingest", {"events": events}, "afternoon-ingest")
        return self.edit("publish", {"expected_generation": generation, "revision": self.active_revision()},
                         "afternoon-publish")["generation"]

    def book(self, generation, limit=40):
        """Take a whole tag book page by page, as a sticker would."""
        rows, page = [], 1
        while True:
            result = self.service.deltas(self.staff, limit=limit, generation=generation, page=page)
            rows.extend(result["changes"])
            if not result["has_more"]:
                return rows, result
            page += 1


class ShelfStatusTests(TagBookCase):
    def test_rollback_leaves_drafted_reels_waiting_and_restored_reels_on_the_shelf(self):
        morning = self.morning(32)
        generation, revision = morning, self.active_revision()
        for trip in range(4):
            events = []
            for index in range(trip * 8, trip * 8 + 8):
                events.append(reel(f"NEW-{index:04d}", 20))
                events.append({"id": f"OLD-{index:04d}", "sequence": 2,
                               "record": {"id": f"OLD-{index:04d}", "qty": 40, **REEL}})
            self.edit("ingest", {"events": events}, f"trip-{trip}")
            published = self.edit("publish", {"expected_generation": generation, "revision": revision},
                                  f"trip-publish-{trip}")
            rolled = self.edit("rollback", {"expected_generation": published["generation"],
                                           "target_generation": morning}, f"trip-rollback-{trip}")
            generation = rolled["generation"]
        rows, _ = self.book(generation)
        new = [row for row in rows if row["id"].startswith("NEW-")]
        old = [row for row in rows if row["id"].startswith("OLD-")]
        # Restored membership: every old reel is back on the shelf, new reels are not.
        self.assertEqual(sum(row["on_shelf"] for row in new), 0)
        self.assertEqual(sum(row["on_shelf"] for row in old), 32)
        # Old reels keep the topped-up count even though the catalog was restored.
        self.assertEqual({row["qty"] for row in old}, {40})
        # Every reel appears exactly once in the book.
        self.assertEqual(len({row["id"] for row in rows}), 64)

    def test_legacy_page_flags_drafted_reel_as_waiting_after_rollback(self):
        morning = self.morning(8)
        revision = self.active_revision()
        self.edit("ingest", {"events": [reel("NEW-0000", 20)]}, "draft")
        published = self.edit("publish", {"expected_generation": morning, "revision": revision}, "publish")
        self.edit("rollback", {"expected_generation": published["generation"], "target_generation": morning},
                  "rollback")
        page = self.service.deltas(self.staff, after=morning, limit=100)
        drafted = [row for row in page["changes"] if row["id"] == "NEW-0000"]
        self.assertEqual(len(drafted), 1)
        self.assertFalse(drafted[0]["on_shelf"])
        self.assertTrue(drafted[0]["after_publication"])


class BookPagingTests(TagBookCase):
    def setUp(self):
        super().setUp()
        self.morning_generation = self.morning(640)
        self.afternoon_generation = self.afternoon(640, self.morning_generation)

    def assert_complete_book(self, rows):
        ids = [row["id"] for row in rows]
        new = [row for row in rows if row["id"].startswith("NEW-")]
        old = [row for row in rows if row["id"].startswith("OLD-")]
        self.assertEqual(len(ids), 1280)
        self.assertEqual(len(set(ids)), 1280)
        self.assertEqual(len(new), 640)
        self.assertEqual(len(old), 640)
        self.assertEqual({row["qty"] for row in old}, {40})
        return new, old

    def test_afternoon_book_has_every_reel_once_with_topped_up_old_counts(self):
        rows, last = self.book(self.afternoon_generation)
        new, old = self.assert_complete_book(rows)
        self.assertTrue(all(row["on_shelf"] for row in new))
        self.assertTrue(all(row["on_shelf"] for row in old))
        self.assertFalse(last["has_more"])

    def test_morning_book_still_has_every_reel_once_with_topped_up_old_counts(self):
        rows, _ = self.book(self.morning_generation)
        self.assert_complete_book(rows)

    def test_same_generation_same_page_is_stable_and_pages_are_disjoint(self):
        first = self.service.deltas(self.staff, limit=40, generation=self.afternoon_generation, page=1)
        retry = self.service.deltas(self.staff, limit=40, generation=self.afternoon_generation, page=1)
        second = self.service.deltas(self.staff, limit=40, generation=self.afternoon_generation, page=2)
        self.assertEqual(first["changes"], retry["changes"])
        self.assertEqual(first["token"], f"{self.afternoon_generation}:1")
        self.assertFalse({row["id"] for row in first["changes"]} & {row["id"] for row in second["changes"]})

    def test_unpublished_draft_does_not_shift_a_pinned_page(self):
        first = self.service.deltas(self.staff, limit=40, generation=self.afternoon_generation, page=2)
        self.edit("ingest", {"events": [reel("ZZZ-0000", 20)]}, "unpublished")
        retry = self.service.deltas(self.staff, limit=40, generation=self.afternoon_generation, page=2)
        self.assertEqual(first["changes"], retry["changes"])
        self.assertEqual(first["ceiling"], retry["ceiling"])

    def test_retrying_every_page_never_duplicates_a_reel(self):
        rows = []
        for page in range(1, 33):
            result = self.service.deltas(self.staff, limit=40, generation=self.afternoon_generation, page=page)
            rows.extend(row["id"] for row in result["changes"])
            # Retry the same page, as a dropped connection would.
            again = self.service.deltas(self.staff, limit=40, generation=self.afternoon_generation, page=page)
            self.assertEqual(result["changes"], again["changes"])
        self.assertEqual(len(rows), 1280)
        self.assertEqual(len(set(rows)), 1280)

    def test_reconnect_reports_both_ways_to_finish_a_book(self):
        pinned = self.service.deltas(self.staff, limit=40, generation=self.morning_generation, page=1)
        self.assertTrue(pinned["resume"]["stale"])
        self.assertEqual(pinned["resume"]["action"], "choose")
        self.assertEqual(pinned["resume"]["options"], ["continue", "restart"])
        self.assertEqual(pinned["resume"]["continue"]["generation"], self.morning_generation)
        self.assertEqual(pinned["resume"]["restart"]["generation"], self.afternoon_generation)
        # Following either route still yields one complete book per catalog.
        self.assert_complete_book(self.book(self.morning_generation)[0])
        self.assert_complete_book(self.book(self.afternoon_generation)[0])

    def test_live_book_reports_continue_without_a_choice(self):
        page = self.service.deltas(self.staff, limit=40, generation=self.afternoon_generation, page=1)
        self.assertFalse(page["resume"]["stale"])
        self.assertEqual(page["resume"]["action"], "continue")

    def test_page_fetch_p95_stays_under_budget_with_four_stickers(self):
        def take_book(_):
            latencies, page = [], 1
            while True:
                started = time.perf_counter()
                result = self.service.deltas(self.staff, limit=40,
                                             generation=self.afternoon_generation, page=page)
                latencies.append((time.perf_counter() - started) * 1000)
                if not result["has_more"]:
                    return latencies
                page += 1

        with ThreadPoolExecutor(max_workers=4) as pool:
            samples = sorted(value for row in pool.map(take_book, range(4)) for value in row)
        p95 = samples[max(0, int(len(samples) * 0.95) - 1)]
        self.assertLessEqual(p95, 35, f"p95 page fetch was {p95:.1f} ms")
