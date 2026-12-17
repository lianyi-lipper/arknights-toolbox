import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import record_store as store


def merge(old, new):
    result = {(r['gachaTs'], r['pos']): r for r in new}
    result.update({(r['gachaTs'], r['pos']): r for r in old})
    return list(result.values())


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'gacha_records.json'
        self.old = [{'gachaTs': '1', 'pos': 0, 'name': '\u660e\u65e5'}]
        self.new = [{'gachaTs': '2', 'pos': 0}]
        self.original = json.dumps(self.old, ensure_ascii=False).encode('utf-8')
        self.path.write_bytes(self.original)

    def save(self, day=date(2026, 9, 15)):
        return store.save(self.path, self.new, merge, day)

    def test_append_and_restore_exact_bytes(self):
        self.save()
        self.assertEqual(len(store.load(self.path)), 2)
        backup = self.path.parent / 'backups/daily/2026-09-15.json'
        restored = self.path.parent / 'restored.json'
        store.restore(backup, restored)
        self.assertEqual(restored.read_bytes(), self.original)
        with self.assertRaises(FileExistsError):
            store.restore(backup, self.path)

    def test_corruption_stops_without_overwrite(self):
        for content in [b'{', b'[]', b'{}', b'[{"pos":0}]']:
            self.path.write_bytes(content)
            with self.assertRaises(ValueError):
                self.save()
            self.assertEqual(self.path.read_bytes(), content)

    def test_replace_failure_preserves_history(self):
        replace = store.os.replace
        def interrupted(source, destination):
            if Path(destination) == self.path:
                raise OSError('simulated interruption')
            replace(source, destination)
        with patch.object(store.os, 'replace', side_effect=interrupted):
            with self.assertRaises(OSError):
                self.save()
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertFalse(list(self.path.parent.glob('*.tmp')))

    def test_history_loss_rejected(self):
        with self.assertRaises(ValueError):
            store.save(self.path, self.new, lambda old, new: new)
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_bad_checksum_blocks_save_and_restore(self):
        self.save()
        backup = self.path.parent / 'backups/daily/2026-09-15.json'
        backup.write_bytes(b'[]')
        before = self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.save()
        with self.assertRaises(ValueError):
            store.restore(backup, self.path.parent / 'restore.json')
        self.assertEqual(self.path.read_bytes(), before)

    def test_missing_history_with_backups_rejected(self):
        self.save()
        self.path.unlink()
        with self.assertRaises(ValueError):
            self.save()
        self.assertFalse(self.path.exists())

    def test_retention_keeps_monthly_and_first_daily(self):
        self.save(date(2026, 8, 1))
        self.save(date(2026, 8, 1))
        root = self.path.parent / 'backups'
        self.assertEqual(store.verify_backup(root / 'daily/2026-08-01.json'), self.original)
        self.save(date(2026, 9, 15))
        self.assertFalse((root / 'daily/2026-08-01.json').exists())
        self.assertEqual(store.verify_backup(root / 'monthly/2026-08.json'), self.original)

    def test_overlapping_writer_rejected(self):
        with store.locked(self.path):
            with self.assertRaises(OSError):
                self.save()
        self.assertEqual(self.path.read_bytes(), self.original)


if __name__ == '__main__':
    unittest.main()
