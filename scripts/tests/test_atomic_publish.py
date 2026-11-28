"""Atomic publish group: staging directory + single atomic pointer swap.

Published group lives in versions/<data_version>/; readers read ONLY the single
pointer (CURRENT.json). Nothing published is individually replaced before the
one pointer swap. On failure/interruption old pointer + old group are intact;
no half-old-half-new mixed version is readable.
"""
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
POINTER = bs.POINTER_NAME


def read_pointer(dest: Path):
    return json.loads((dest / POINTER).read_text())


def group_dir(dest: Path, version: str) -> Path:
    return dest / bs.VERSIONS_DIR / version


class TestAtomicPublishGroup(unittest.TestCase):
    def _seed_old(self, dest: Path):
        old_versioned = group_dir(dest, "old-version")
        old_versioned.mkdir(parents=True)
        for n in GROUP:
            (old_versioned / n).write_bytes((f"OLD {n}").encode())
        (dest / POINTER).write_text(json.dumps({"data_version": "old-version", "group": f"{bs.VERSIONS_DIR}/old-version"}))

    def test_no_published_path_replaced_before_single_pointer_swap(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td); self._seed_old(dest)
            old_pointer = (dest / POINTER).read_bytes()
            calls = []
            real = os.replace
            def spy(src, dst, *a, **k):
                calls.append((Path(src), Path(dst)))
                return real(src, dst, *a, **k)

            outputs = [(n, f"NEW {n}".encode()) for n in GROUP]
            bs.atomic_publish_group(outputs, dest_dir=dest, version="new-version", replace_fn=spy)

            pointer_calls = [c for c in calls if c[1].name == POINTER]
            self.assertEqual(len(pointer_calls), 1, "exactly one pointer swap")
            ptr_idx = calls.index(pointer_calls[0])
            old_ver = group_dir(dest, "old-version")
            # no published path individually replaced before the pointer swap
            for src, dst in calls[:ptr_idx]:
                self.assertNotEqual(dst, dest / POINTER)
                self.assertFalse(str(dst).startswith(str(old_ver)), f"touched old published {dst}")
                self.assertNotIn(dst.name, GROUP, f"published file replaced before pointer: {dst}")
            # last call IS the pointer swap
            self.assertEqual(calls[-1][1].name, POINTER)
            # new group complete in versioned dir
            for n in GROUP:
                self.assertEqual((group_dir(dest, "new-version") / n).read_bytes(), f"NEW {n}".encode())
            self.assertEqual(read_pointer(dest)["data_version"], "new-version")

    def test_kill_during_staging_keeps_old_group(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td); self._seed_old(dest)
            old_pointer = (dest / POINTER).read_bytes()
            old_files = {n: (group_dir(dest, "old-version") / n).read_bytes() for n in GROUP}
            # fail writing the second staged file -> process dies during staging write
            real_replace = os.replace
            def kill(src, dst, *a, **k):
                raise KeyboardInterrupt("killed during staging")
            # make a staged write fail: patch replace to die; nothing published yet
            with self.assertRaises(BaseException):
                bs.atomic_publish_group([(n, b"NEW") for n in GROUP], dest_dir=dest, version="new-version", replace_fn=kill)
            # old pointer + old group byte-identical; no mixed; no readable new group
            self.assertEqual((dest / POINTER).read_bytes(), old_pointer)
            for n in GROUP:
                self.assertEqual((group_dir(dest, "old-version") / n).read_bytes(), old_files[n])
            self.assertFalse(group_dir(dest, "new-version").exists())
            self.assertEqual(read_pointer(dest)["data_version"], "old-version")

    def test_first_published_step_then_terminate_keeps_old(self):
        # simulate dying immediately after the first publish replacement (staging->versioned),
        # before the pointer swap. Old group + pointer remain readable; no mixed version.
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td); self._seed_old(dest)
            old_pointer = (dest / POINTER).read_bytes()
            real = os.replace
            def die_after_first_published(src, dst, *a, **k):
                r = real(src, dst, *a, **k)
                if Path(dst).name != POINTER:
                    raise RuntimeError("process terminated after first published replacement")
                return r
            with self.assertRaises(RuntimeError):
                bs.atomic_publish_group([(n, b"NEW") for n in GROUP], dest_dir=dest, version="new-version", replace_fn=die_after_first_published)
            self.assertEqual((dest / POINTER).read_bytes(), old_pointer)
            self.assertEqual(read_pointer(dest)["data_version"], "old-version")
            # no readable mixed version at old location
            for n in GROUP:
                self.assertEqual((group_dir(dest, "old-version") / n).read_bytes(), f"OLD {n}".encode())
            # any leftover new versioned group is COMPLETE (not half), not pointed to
            if group_dir(dest, "new-version").exists():
                for n in GROUP:
                    self.assertTrue((group_dir(dest, "new-version") / n).exists(), n)

    def test_pointer_failure_keeps_old(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td); self._seed_old(dest)
            old_pointer = (dest / POINTER).read_bytes()
            real = os.replace
            def flaky(src, dst, *a, **k):
                if Path(dst).name == POINTER:
                    raise OSError("simulated pointer write failure")
                return real(src, dst, *a, **k)
            with self.assertRaises(OSError):
                bs.atomic_publish_group([(n, b"NEW") for n in GROUP], dest_dir=dest, version="new-version", replace_fn=flaky)
            self.assertEqual((dest / POINTER).read_bytes(), old_pointer)
            self.assertEqual(read_pointer(dest)["data_version"], "old-version")
            for n in GROUP:
                self.assertEqual((group_dir(dest, "old-version") / n).read_bytes(), f"OLD {n}".encode())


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
            evidence = root / "empty-evidence.json"
            evidence.write_text(json.dumps({"schema_version": "v1", "venues": {}}), encoding="utf-8")
            argv = ["--offline-dir", str(batch), "--output-dir", str(out), "--no-geocode",
                    "--venue-evidence", str(evidence),
                    "--baseline-counts", json.dumps({c: 1 for c in STATE_NAMES})]

            rc1 = update_data.main(argv + ["--retrieved-at", "2026-11-28"])
            self.assertEqual(rc1, 0)
            # readers read via pointer
            ptr = json.loads((out / bs.POINTER_NAME).read_text())
            old_version = ptr["data_version"]
            old_group = out / ptr["group"]
            old_snap = (old_group / "venues.v1.json").read_bytes()
            old_manifest = (old_group / "manifest.json").read_bytes()
            old_manifest_j = json.loads(old_manifest)
            self.assertEqual(old_manifest_j["retrieved_at"], "2026-11-28")

            real_replace = os.replace
            def flaky(src, dst, *a, **k):
                # simulate dying on/around publish, before pointer swap
                if Path(dst).name == bs.POINTER_NAME or Path(dst).name == "manifest.json":
                    raise OSError("simulated manifest/publish write failure")
                return real_replace(src, dst, *a, **k)

            with mock.patch.object(update_data, "REPLACE", new=flaky):
                rc2 = update_data.main(argv + ["--retrieved-at", "2027-01-01"])
            self.assertNotEqual(rc2, 0)

            # pointer unchanged; old data_version + retrieved_at + snapshot content unchanged
            ptr2 = json.loads((out / bs.POINTER_NAME).read_text())
            self.assertEqual(ptr2["data_version"], old_version)
            m2 = json.loads((old_group / "manifest.json").read_text())
            self.assertEqual(m2["data_version"], old_manifest_j["data_version"])
            self.assertEqual(m2["retrieved_at"], "2026-11-28")
            self.assertEqual((old_group / "venues.v1.json").read_bytes(), old_snap)
            self.assertEqual((old_group / "manifest.json").read_bytes(), old_manifest)
            self.assertEqual(json.loads((old_group / "venues.v1.json").read_text())["retrieved_at"], "2026-11-28")
            self.assertEqual(json.loads((old_group / "venues.v1.json").read_text())["data_version"], m2["data_version"])


if __name__ == "__main__":
    unittest.main()
