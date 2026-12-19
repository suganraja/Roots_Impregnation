from datetime import date, datetime, timedelta
from types import SimpleNamespace
import unittest

from app.core.time_utils import utc_now
from app.batch_manager.global_live_ids import daily_identifier, next_daily_number
from app.services.global_live_coordinator import GlobalLiveCoordinator


class GlobalLiveIdentifierTests(unittest.TestCase):
    def test_daily_sequences_ignore_other_dates_and_legacy_ids(self):
        day = date(2026, 12, 11)
        values = [
            "BASKET-20261210-0008",
            "BASKET-20261211-0003",
            "BASKET-20261211-invalid",
            "BASKET-004",
        ]

        self.assertEqual(next_daily_number("BASKET", day, values), 4)
        self.assertEqual(daily_identifier("BASKET", day, 4, 4), "BASKET-20261211-0004")
        self.assertEqual(daily_identifier("BATCH", day, 2, 3), "BATCH-20261211-002")

    def test_daily_identifier_rejects_invalid_sequence_arguments(self):
        with self.assertRaises(ValueError):
            daily_identifier("BATCH", date(2026, 12, 11), 0, 3)

    def test_identity_matching_holds_when_evidence_is_tied_or_stale(self):
        at = utc_now()
        first = SimpleNamespace(
            last_seen_at=at,
            process_state={"_identity_signature": [1.0, 0.0]},
        )
        detection = {"_identity_signature": [1.0, 0.0]}

        self.assertIs(
            GlobalLiveCoordinator._best_identity_match([first], detection, at),
            first,
        )
        duplicate = SimpleNamespace(
            last_seen_at=at,
            process_state={"_identity_signature": [1.0, 0.0]},
        )
        self.assertIsNone(
            GlobalLiveCoordinator._best_identity_match(
                [first, duplicate], detection, at
            )
        )
        self.assertIsNone(
            GlobalLiveCoordinator._best_identity_match(
                [first], detection, at + timedelta(seconds=121)
            )
        )


if __name__ == "__main__":
    unittest.main()
