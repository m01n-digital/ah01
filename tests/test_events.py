"""Pending corrections in the snapshot held by a report writer."""
from tests.helpers import IsolatedCase

from ah01 import events


class PendingCorrections(IsolatedCase):
    def test_only_open_corrections_for_this_worker_in_sequence_order(self):
        with events.transaction(self.tmp) as journal:
            journal.append("correction", target="builder")
            journal.append("close", target="builder")
            journal.append("task", target="builder", task="builder@2")
            first = journal.append("correction", target="builder")
            other = journal.append("correction", target="reviewer")
            settled = journal.append("correction", target="builder")
            last = journal.append("correction", target="builder")
            journal.append("ack", actor="reviewer", event_id=first["id"])
            journal.append("ack", actor="builder", event_id=settled["id"])
            self.assertEqual(events.pending_corrections(journal.records, "builder"), [first, last])
            self.assertEqual(events.pending_corrections(journal.records, "reviewer"), [other])
