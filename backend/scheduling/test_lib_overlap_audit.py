from datetime import time
from types import SimpleNamespace
from uuid import uuid4

from django.test import SimpleTestCase

from scheduling.lib_overlap_audit import intervals_overlap, overlapped_slot_ids


class LibIntervalAuditTests(SimpleTestCase):
    def setUp(self):
        self.template_id = uuid4()
        self.slots = [SimpleNamespace(pk=uuid4(), start_time=time(hour), end_time=time(hour + 1))
                      for hour in (9, 10, 11, 12)]
        self.mapping = {self.template_id: self.slots}

    def entry(self, start_index, length):
        return SimpleNamespace(pk=uuid4(), start_slot=SimpleNamespace(template_id=self.template_id),
                               start_slot_id=self.slots[start_index].pk, block_length=length)

    def test_half_open_interval_does_not_count_adjacent_period(self):
        self.assertFalse(intervals_overlap(9 * 60, 10 * 60, 10 * 60, 11 * 60))
        self.assertTrue(intervals_overlap(9 * 60, 11 * 60, 10 * 60, 11 * 60))

    def test_two_period_practical_started_before_lib_is_detected(self):
        entry = self.entry(0, 2)
        self.assertEqual(overlapped_slot_ids(entry, 10 * 60, 11 * 60, self.mapping),
                         [str(self.slots[1].pk)])

    def test_single_period_practical_overlap(self):
        entry = self.entry(1, 1)
        self.assertEqual(overlapped_slot_ids(entry, 10 * 60, 11 * 60, self.mapping),
                         [str(self.slots[1].pk)])

    def test_long_block_counts_actual_occupied_slots(self):
        entry = self.entry(0, 3)
        self.assertEqual(overlapped_slot_ids(entry, 10 * 60, 12 * 60, self.mapping),
                         [str(self.slots[1].pk), str(self.slots[2].pk)])

    def test_invalid_block_does_not_silently_truncate(self):
        with self.assertRaises(ValueError):
            overlapped_slot_ids(self.entry(3, 2), 12 * 60, 13 * 60, self.mapping)

    def test_one_block_touching_two_lib_cells_is_one_unique_entry(self):
        entry = self.entry(0, 3)
        hits = [str(entry.pk) for start, end in ((10 * 60, 11 * 60), (11 * 60, 12 * 60))
                if overlapped_slot_ids(entry, start, end, self.mapping)]
        self.assertEqual(len(hits), 2)
        self.assertEqual(len(set(hits)), 1)
