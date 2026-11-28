"""Atomic publish group: all outputs succeed together or keep old versions."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "scripts" / "tests"))

import bamf_snapshot as bs  # noqa: E402
import update_data  # noqa: E402
from test_bamf_snapshot import make_xlsx, base_row, STATE_NAMES  # noqa: E402

GROUP = ["venues.v1.json", "manifest.json", "diff-report.json", "geocode-manual-queue.json"]


class TestAtomicPublishGroupUnit(unittest.TestCase):
    def test_manifest_failure_rolls_back_everything(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            old = {n: (f"OLD {n}\n".encode()) for n in GROUP}
            for n, b in old.items():
                (d / n).write_bytes(b)
            outputs = [(d / n, f"NEW {n}\n".encode()) for n in GROUP]

            real_replace = os.replace
            def flaky(src, dst, *a, **k):
                if Path(dst).name == "manifest.json":
                    raise OSError("simulated manifest write failure")
                return real_replace(src, dst, *a, **k)

            with self.assertRaises(OSError):
                bs.atomic_publish_group(outputs, replace_fn=flaky)

            for n in GROUP:
                self.assertEqual((d / n).read_bytes(), old[n], f"{n} changed")
            # no temp/new leftovers, no half-old-half-new
            leftovers = [p.name for p in d.iterdir() if p.name.endswith(".tmp") or p.name.endswith(".bak")]
            self.assertEqual(leftovers, [])
            self.assertEqual(sorted(p.name for p in d.iterdir()), sorted(GROUP))

    def test_all_succeed_together(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            outputs = [(d / n, b"x") for n in GROUP]
            bs.atomic_publish_group(outputs)
            for n in GROUP:
                self.assertEqual((d / n).read_bytes(), b"x")

    def test_new_files_removed_on_rollback(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            outputs = [(d / GROUP[0], b"new-snap"), (d / GROUP[1], b"new-manifest")]
            def flaky(src, dst, *a, **k):
                if Path(dst).name == GROUP[1]:
                    raise OSError("boom")
                return os.replace(src, dst, *a, **k)
            with self.assertRaises(OSError):
                bs.atomic_publish_group(outputs, replace_fn=flaky)
            self.assertEqual(list(d.iterdir()), [], "no new files left on rollback")


class TestCliAtomicPublish(unittest.TestCase):
    def _batch(self, root: Path):
        batch = root / "batch"; batch.mkdir(parents=True)
        for code in STATE_NAMES:
            make_xlsx(batch / f"{code}.xlsx", code,
                      data_rows=[base_row(name=f"VHS {code}", plz="03130", ort=STATE_NAMES[code], street="Str. 1", kreis=None)])
        return batch

    def test_simulated_manifest_write_failure_keeps_old_snapshot_and_dates(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); out = root / "out"; out.mkdir()
            batch = self._batch(root)
            argv = ["--offline-dir", str(batch), "--output-dir", str(out), "--no-geocode",
                    "--baseline-counts", json.dumps({c: 1 for c in STATE_NAMES})]

            rc1 = update_data.main(argv + ["--retrieved-at", "2026-11-28"])
            self.assertEqual(rc1, 0)
            snap_path = out / "venues.v1.json"; man_path = out / "manifest.json"
            old_snap = snap_path.read_bytes(); old_manifest = man_path.read_bytes()
            old_manifest_j = json.loads(old_manifest)
            self.assertEqual(old_manifest_j["retrieved_at"], "2026-11-28")

            real_replace = os.replace
            def flaky(src, dst, *a, **k):
                if Path(dst).name == "manifest.json":
                    raise OSError("simulated manifest write failure")
                return real_replace(src, dst, *a, **k)

            with mock.patch.object(update_data, "REPLACE", new=flaky):
                rc2 = update_data.main(argv + ["--retrieved-at", "2027-01-01"])
            self.assertNotEqual(rc2, 0)

            # old snapshot byte-identical; old manifest data_version + retrieved_at unchanged
            self.assertEqual(snap_path.read_bytes(), old_snap)
            self.assertEqual(man_path.read_bytes(), old_manifest)
            m2 = json.loads(man_path.read_text())
            self.assertEqual(m2["data_version"], old_manifest_j["data_version"])
            self.assertEqual(m2["retrieved_at"], "2026-11-28")
            self.assertEqual(json.loads(snap_path.read_text())["retrieved_at"], "2026-11-28")
            # no half-old-half-new combination, no temp leftovers
            names = sorted(p.name for p in out.iterdir())
            self.assertEqual(names, sorted(GROUP))
            self.assertFalse(any(n.endswith(".tmp") or n.endswith(".bak") for n in names))
            self.assertEqual(json.loads(snap_path.read_text())["data_version"], m2["data_version"])


if __name__ == "__main__":
    unittest.main()
