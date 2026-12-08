"""Offline journal boundary and recovery tests using disposable synthetic workspaces."""
from argparse import Namespace
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Blitz/setup"))
from ar_cli import run
from ar_journal import FORMAT, ZERO, copy_workspace, digest, journal, legacy, post, publish_copy, workspace


def invoice(identifier):
    return {"type": "invoice", "id": identifier, "date": "2026-05-01", "due": "2026-05-15",
            "customer": "Example Violet", "currency": "USD", "amount": "12.50"}


class JournalBoundariesTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ledger = self.root / "ledger"
        publish_copy(self.ledger, [])

    def submit(self, revision, *events, request=None, source=None):
        return post(self.ledger, revision, request or f"batch-{revision}", "Example Desk",
                    "synthetic-input", list(events), source)

    def verify(self, head=None):
        return run(Namespace(ar_action="verify", workspace=self.ledger, expect_head=head))

    def test_changed_entry_rejected_before_verify_or_copy(self):
        head = self.submit(0, invoice("A1"))["head"]
        path = self.ledger / "000001.json"
        raw = json.loads(path.read_bytes())
        raw["evidence"] = "changed after posting"
        path.write_text(json.dumps(raw), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.verify(head)
        with self.assertRaisesRegex(ValueError, "integrity"):
            copy_workspace(self.ledger, self.root / "copy", head)
        self.assertFalse((self.root / "copy").exists())

    def test_removing_last_revision_preserves_valid_prefix_but_fails_pinned_head(self):
        first = self.submit(0, invoice("A1"))["head"]
        last = self.submit(1, invoice("A2"))["head"]
        (self.ledger / "000002.json").unlink()
        self.assertEqual(self.verify()["head"], first)
        with self.assertRaisesRegex(ValueError, "trusted head mismatch"):
            self.verify(last)

    def test_missing_middle_revision_and_unrecognized_members_rejected(self):
        self.submit(0, invoice("A1"))
        self.submit(1, invoice("A2"))
        self.submit(2, invoice("A3"))
        middle = self.ledger / "000002.json"
        original = middle.read_bytes()
        middle.unlink()
        with self.assertRaisesRegex(ValueError, "gap"):
            self.verify()
        middle.write_bytes(original)
        (self.ledger / "draft.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unexpected workspace member"):
            self.verify()

    def test_moved_workspace_in_protected_location_refuses_post(self):
        for label in (".git", ".baseline", "plugins"):
            with self.subTest(label=label):
                moved = self.root / label / "ledger"
                moved.mkdir(parents=True)
                (moved / "format").write_bytes(FORMAT.encode())
                with self.assertRaisesRegex(ValueError, "protected"):
                    post(moved, 0, "request", "Example Desk", "fixture", [invoice("A1")])
                self.assertEqual({p.name for p in moved.iterdir()}, {"format"})

    def test_incorrect_format_or_file_as_workspace_refused(self):
        marker = self.ledger / "format"
        marker.write_bytes(b"unknown format")
        with self.assertRaisesRegex(ValueError, "unrecognized"):
            workspace(self.ledger)
        with self.assertRaisesRegex(ValueError, "separate AR workspace"):
            workspace(marker)

    def test_backups_and_restores_must_match_pin_and_use_vacant_sibling(self):
        head = self.submit(0, invoice("A1"))["head"]
        backup = self.root / "backup"
        restore = self.root / "restored"
        with self.assertRaisesRegex(ValueError, "expected head differs"):
            copy_workspace(self.ledger, backup, ZERO)
        self.assertFalse(backup.exists())
        with self.assertRaisesRegex(ValueError, "outside the source"):
            copy_workspace(self.ledger, self.ledger / "backup", head)
        self.assertEqual(copy_workspace(self.ledger, backup, head)["head"], head)
        with self.assertRaisesRegex(ValueError, "occupied"):
            copy_workspace(backup, self.ledger, head)
        with self.assertRaisesRegex(ValueError, "expected head differs"):
            copy_workspace(backup, restore, ZERO)
        self.assertFalse(restore.exists())
        self.assertEqual(copy_workspace(backup, restore, head)["head"], head)
        self.assertEqual((restore / "000001.json").read_bytes(), (self.ledger / "000001.json").read_bytes())

    def test_rejected_compound_labels_amounts_dates_and_revision_leave_head_unchanged(self):
        for field, bad in (("customer", {}), ("amount", 12.5), ("amount", True), ("date", []),
                           ("id", {}), ("due", None), ("currency", ["USD"]), ("type", {})):
            with self.subTest(field=field, bad=bad):
                record = {**invoice("A1"), field: bad}
                with self.assertRaises(ValueError):
                    self.submit(0, record)
        for bad in (False, True, 0.0, -1):
            with self.subTest(revision=bad), self.assertRaisesRegex(ValueError, "expected revision"):
                self.submit(bad, invoice("A1"))
        self.assertEqual(self.verify()["head"], ZERO)

    def test_empty_source_provenance_and_idempotent_migration(self):
        raw = b'{"schema_version":1,"invoices":[],"settlements":[]}'
        source = digest(raw)
        self.assertEqual(legacy(raw), [])
        with self.assertRaisesRegex(ValueError, "nonempty"):
            self.submit(0)
        first = self.submit(0, *legacy(raw), source=source)
        self.assertEqual((first["revision"], first["events"]), (1, 0))
        again = self.submit(0, *legacy(raw), source=source)
        self.assertEqual((again["result"], again["head"]), ("replayed", first["head"]))
        self.assertEqual(journal(self.ledger)["history"][0]["source_sha256"], source)
        self.assertEqual(self.submit(1, invoice("A1"))["revision"], 2)

    def test_invalid_migration_digests_rejected_before_publication(self):
        for bad in ("truncated", "0" * 65, "g" * 64, [], 0):
            with self.subTest(source=bad), self.assertRaisesRegex(ValueError, "migration provenance"):
                self.submit(0, invoice("A1"), source=bad)
        self.assertEqual(self.verify()["head"], ZERO)


if __name__ == "__main__":
    unittest.main()
