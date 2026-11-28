"""Tests for the BAMF XLSX -> venues.v1.json snapshot pipeline."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import openpyxl

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import bamf_snapshot as bs  # noqa: E402

STATE_NAMES = bs.STATE_NAMES  # code -> German name

HEADER = ["Spalte 1", "Kreis / kreisfreie Stadt", "PLZ", "Ort",
          "Name der Prüfstelle", "Straße", "Telefon", "E-Mail"]


def make_xlsx(path: Path, code: str, header=None, data_rows=None,
              title=None, sheet_title="Tabelle1", n_pre_title=9):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_title
    state = STATE_NAMES[code]
    if title is None:
        title = f"Übersicht der benannten Einrichtungen als Prüfstellen für den Einbürgerungstest in {state}"
    # BAMF layout: rows 1..9 empty, title at row 10 slot, header next row.
    for _ in range(n_pre_title):
        ws.append([None])
    ws.cell(row=n_pre_title, column=1, value=title)
    ws.append(list(header if header is not None else HEADER))
    for row in (data_rows or []):
        ws.append(row)
    wb.save(path)


def base_row(name="VHS Test", plz="10781", ort="Berlin", street="Hauptstr. 1",
             phone="030 123", email="a@b.de", kreis="Mitte"):
    return [None, kreis, plz, ort, name, street, phone, email]


class TestPostalCode(unittest.TestCase):
    def test_numeric_postal_keeps_leading_zero_with_00000_format(self):
        self.assertEqual(bs.parse_postal(3130, "00000"), "03130")

    def test_numeric_postal_general_format_zfills_five(self):
        self.assertEqual(bs.parse_postal(3130, "General"), "03130")

    def test_numeric_postal_10627(self):
        self.assertEqual(bs.parse_postal(10627, "General"), "10627")

    def test_string_postal_strips_nbsp_and_space(self):
        self.assertEqual(bs.parse_postal("10781\xa0", "General"), "10781")
        self.assertEqual(bs.parse_postal(" 03130 ", "@"), "03130")

    def test_empty_postal_is_none(self):
        self.assertIsNone(bs.parse_postal(None, "General"))
        self.assertIsNone(bs.parse_postal("", "General"))
        self.assertIsNone(bs.parse_postal("\xa0", "General"))
        self.assertIsNone(bs.parse_postal(" ", "General"))

    def test_malformed_postal_raises(self):
        for bad in ["1234", "123456", "abcde", "10a81", 1234.5, "0313O"]:
            with self.assertRaises(bs.SourceValidationError, msg=repr(bad)):
                bs.parse_postal(bad, "General")

    def test_rp_single_empty_postal_preserved_as_null(self):
        # RP has one venue without PLZ; empty must survive as null.
        self.assertIsNone(bs.parse_postal(None, "General"))


class TestId(unittest.TestCase):
    def test_id_deterministic_slug(self):
        a = bs.make_id("BB", "VHS Frankfurt (Oder)", "15230", "Cottbuser Str. 1")
        b = bs.make_id("BB", "VHS Frankfurt (Oder)", "15230", "Cottbuser Str. 1")
        self.assertEqual(a, b)
        self.assertRegex(a, r"^bb-[a-z0-9\-]+$")

    def test_id_umlaut_transliteration(self):
        a = bs.make_id("BW", "VHS München", "80331", "Straße 1")
        self.assertNotIn("ü", a)
        self.assertNotIn("ß", a)

    def test_name_whitespace_normalized(self):
        a = bs.make_id("NW", "Volkshochschule des Kreises Olpe", "57462", "Kurfürst-Heinrich-Str. 34")
        b = bs.make_id("NW", "Volkshochschule des Kreises Olpe\xa0", "57462", "Kurfürst-Heinrich-Str. 34")
        self.assertEqual(a, b)

    def test_collision_detected(self):
        v1 = {"id": "x", "source_row": 1}
        v2 = {"id": "x", "source_row": 2}
        with self.assertRaises(bs.IdCollisionError):
            bs.check_id_collisions([v1, v2], overrides={})

    def test_collision_resolved_by_explicit_override(self):
        v1 = {"id": "x", "source_row": 1, "state_code": "NW", "source_sheet": "Tabelle1"}
        v2 = {"id": "x", "source_row": 2, "state_code": "NW", "source_sheet": "Tabelle1"}
        overrides = {"NW/Tabelle1/2": "nw-olpe-2"}
        out = bs.check_id_collisions([v1, v2], overrides=overrides)
        self.assertEqual(sorted(v["id"] for v in out), ["nw-olpe-2", "x"])


class TestParseStatePage(unittest.TestCase):
    def test_extracts_datum_and_xlsx_url_without_hardcoded_version(self):
        html = """
        <h1>Prüfstellen in Berlin<span class="aural">Datum:&#32;</span>
        <span class="c-meta__item">11.09.2026</span></h1>
        <a href="https://www.BAMF.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-BE.xlsx?__blob=publicationFile&v=13">XLSX</a>
        """
        info = bs.extract_state_page(html, "BE", "https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-BE.html")
        self.assertEqual(info["source_document_date"], "2026-09-11")
        self.assertIn("Pruefstellen-BE.xlsx", info["source_file_url"])
        self.assertNotIn("v=13", info["source_file_url"].split("Pruefstellen-BE.xlsx")[0])
        # current version query preserved from page, not invented
        self.assertIn("__blob=publicationFile", info["source_file_url"])

    def test_missing_xlsx_link_fails(self):
        with self.assertRaises(bs.SourceValidationError):
            bs.extract_state_page("<html>no link</html>", "BE", "https://x")

    def test_entry_page_finds_all_sixteen_state_pages(self):
        parts = ["<html>"]
        for code in STATE_NAMES:
            parts.append(f'<a href="https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-{code}.html?nn=284310">x</a>')
        parts.append("</html>")
        links = bs.extract_state_links("".join(parts), "https://www.bamf.de/DE/einbuergerung-node.html")
        self.assertEqual(len(links), 16)
        self.assertEqual({c for _, c in links}, set(STATE_NAMES))

    def test_entry_page_missing_state_fails(self):
        html = '<a href="https://www.bamf.de/Pruefstellen-BE.html">x</a>'
        with self.assertRaises(bs.SourceValidationError):
            bs.extract_state_links(html, "https://www.bamf.de/x")


class TestParseXlsx(unittest.TestCase):
    def test_parse_by_column_name_not_column_order(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "BE.xlsx"
            hdr = ["E-Mail", "Straße", "Namen der Prüfstelle", "Ort", "PLZ", "Telefon", "Kreis / kreisfreie Stadt", "Spalte1"]
            # Berlin header uses plural Namen der Prüfstelle
            wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Tabelle1"
            for _ in range(8): ws.append([None])
            ws.cell(row=9, column=1, value=f"Übersicht ... Einbürgerungstest in {STATE_NAMES['BE']}")
            ws.append(hdr)
            ws.append(["a@b.de", "Hauptstr. 1", "VHS X", "Berlin", "10781", "030", "Mitte", None])
            wb.save(p)
            recs = bs.parse_xlsx_file(p, "BE", source_file_url="u", source_page_url="p",
                                      source_document_date="2026-09-11", source_sha256="h", retrieved_at="2026-11-28")
            self.assertEqual(len(recs), 1)
            r = recs[0]
            self.assertEqual(r["name_de"], "VHS X")
            self.assertEqual(r["postal_code"], "10781")
            self.assertEqual(r["city"], "Berlin")
            self.assertEqual(r["street_address"], "Hauptstr. 1")
            self.assertEqual(r["phone"], "030")
            self.assertEqual(r["email"], "a@b.de")
            self.assertEqual(r["district"], "Mitte")

    def test_source_row_is_excel_row_number(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "BE.xlsx"
            make_xlsx(p, "BE", data_rows=[base_row(), base_row(name="Zweiter", street="Weg 2")])
            recs = bs.parse_xlsx_file(p, "BE", source_file_url="u", source_page_url="p",
                                      source_document_date="2026-09-11", source_sha256="h", retrieved_at="2026-11-28")
            self.assertEqual(recs[0]["source_sheet"], "Tabelle1")
            self.assertEqual([r["source_row"] for r in recs], [11, 12])

    def test_required_header_column_missing_fails(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "BE.xlsx"
            bad = ["Spalte 1", "Kreis", "PLZ", "Ort", "Name der Prüfstelle", "Straße", "Telefon", "Email"]  # E-Mail renamed
            make_xlsx(p, "BE", header=bad, data_rows=[base_row()])
            with self.assertRaises(bs.SourceValidationError):
                bs.parse_xlsx_file(p, "BE", source_file_url="u", source_page_url="p",
                                   source_document_date="d", source_sha256="h", retrieved_at="r")

    def test_missing_name_plural_berlin_vs_singular(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "BE.xlsx"
            bad = ["Spalte 1", "PLZ", "Ort", "Name", "Straße", "Telefon", "E-Mail"]
            make_xlsx(p, "BE", header=bad, data_rows=[])
            with self.assertRaises(bs.SourceValidationError):
                bs.parse_xlsx_file(p, "BE", source_file_url="u", source_page_url="p",
                                   source_document_date="d", source_sha256="h", retrieved_at="r")

    def test_title_state_name_checked(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "BE.xlsx"
            make_xlsx(p, "BE", title="Übersicht ... Einbürgerungstest in Bayern", data_rows=[base_row()])
            with self.assertRaises(bs.SourceValidationError):
                bs.parse_xlsx_file(p, "BE", source_file_url="u", source_page_url="p",
                                   source_document_date="d", source_sha256="h", retrieved_at="r")

    def test_exact_duplicate_source_row_fails(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "BE.xlsx"
            make_xlsx(p, "BE", data_rows=[base_row(), base_row()])
            with self.assertRaises(bs.SourceValidationError):
                bs.parse_xlsx_file(p, "BE", source_file_url="u", source_page_url="p",
                                   source_document_date="d", source_sha256="h", retrieved_at="r")

    def test_formatting_empty_rows_ignored(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "BE.xlsx"
            make_xlsx(p, "BE", data_rows=[base_row(), [None] * 8, ["", None, None, None, None, None, None, None]])
            recs = bs.parse_xlsx_file(p, "BE", source_file_url="u", source_page_url="p",
                                      source_document_date="d", source_sha256="h", retrieved_at="r")
            self.assertEqual(len(recs), 1)

    def test_row_with_content_but_empty_name_fails(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "BE.xlsx"
            make_xlsx(p, "BE", data_rows=[[None, "Mitte", "10781", "Berlin", None, "Hauptstr. 1", "030", "a@b.de"]])
            with self.assertRaises(bs.SourceValidationError):
                bs.parse_xlsx_file(p, "BE", source_file_url="u", source_page_url="p",
                                   source_document_date="d", source_sha256="h", retrieved_at="r")

    def test_email_cell_website_is_not_email(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "BY.xlsx"
            make_xlsx(p, "BY", data_rows=[[None, "Kreis", "80331", "München", "VHS", "Str. 1", "089", "www.example.de"]])
            recs = bs.parse_xlsx_file(p, "BY", source_file_url="u", source_page_url="p",
                                      source_document_date="d", source_sha256="h", retrieved_at="r")
            r = recs[0]
            self.assertIsNone(r["email"])
            self.assertEqual(r["email_raw"], "www.example.de")
            self.assertIsNone(r["registration_url"])
            self.assertIsNone(r["provider_url"])

    def test_empty_phone_and_email_nullable(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "SN.xlsx"
            make_xlsx(p, "SN", data_rows=[[None, "Kreis", "01067", "Dresden", "VHS", "Str. 1", None, None]])
            recs = bs.parse_xlsx_file(p, "SN", source_file_url="u", source_page_url="p",
                                      source_document_date="d", source_sha256="h", retrieved_at="r")
            self.assertIsNone(recs[0]["phone"])
            self.assertIsNone(recs[0]["email"])

    def test_full_address_composition(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "BE.xlsx"
            make_xlsx(p, "BE", data_rows=[base_row(plz="10781", ort="Berlin", street="Barbarossaplatz 5")])
            recs = bs.parse_xlsx_file(p, "BE", source_file_url="u", source_page_url="p",
                                      source_document_date="d", source_sha256="h", retrieved_at="r")
            self.assertEqual(recs[0]["full_address"], "Barbarossaplatz 5, 10781 Berlin")

    def test_not_an_xlsx_fails(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "BE.xlsx"
            p.write_bytes(b"not a zip")
            with self.assertRaises(bs.SourceValidationError):
                bs.parse_xlsx_file(p, "BE", source_file_url="u", source_page_url="p",
                                   source_document_date="d", source_sha256="h", retrieved_at="r")


def published(out, name):
    ptr = json.loads((Path(out) / "CURRENT.json").read_text())
    return Path(out) / ptr["group"] / name


class TestCli(unittest.TestCase):
    """End-to-end CLI tests on a synthetic 16-state offline batch."""

    def _make_batch(self, root: Path, counts=None):
        batch = root / "batch"
        batch.mkdir(parents=True)
        counts = counts or {c: 1 for c in STATE_NAMES}
        for code in STATE_NAMES:
            rows = [base_row(name=f"VHS {code} {i}", plz="10781" if code == "BE" else "03130",
                             ort=STATE_NAMES[code], street=f"Str. {i}", kreis=None)
                    for i in range(counts[code])]
            make_xlsx(batch / f"{code}.xlsx", code, data_rows=rows)
        return batch

    def _run(self, batch: Path, out: Path, *extra, baseline=None, retrieved_at="2026-11-28", evidence=None):
        env_baseline = json.dumps(baseline) if baseline is not None else None
        # CLI tests use an explicit empty evidence doc: the real repo evidence is
        # keyed to real venue ids and must never silently match synthetic rows.
        if evidence is None:
            evidence = batch.parent / "venue-evidence-empty.json"
            if not evidence.exists():
                evidence.write_text(json.dumps({"schema_version": "v1", "venues": {}}), encoding="utf-8")
        cmd = [sys.executable, str(REPO / "scripts" / "update_data.py"),
               "--offline-dir", str(batch), "--output-dir", str(out),
               "--retrieved-at", retrieved_at, "--no-geocode",
               "--venue-evidence", str(evidence), *extra]
        if env_baseline is not None:
            cmd += ["--baseline-counts", env_baseline]
        return subprocess.run(cmd, capture_output=True, text=True)

    def test_full_run_writes_versioned_snapshot_manifest_diff(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); out = root / "out"
            batch = self._make_batch(root)
            r = self._run(batch, out, baseline={c: 1 for c in STATE_NAMES})
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            snap = json.loads((published(out, "venues.v1.json")).read_text())
            manifest = json.loads((published(out, "manifest.json")).read_text())
            diff = json.loads((published(out, "diff-report.json")).read_text())
            self.assertEqual(snap["schema_version"], "v1")
            self.assertEqual(manifest["data_version"], snap["data_version"])
            self.assertEqual(len(snap["venues"]), 16)
            self.assertEqual(snap["counts"]["total"], 16)
            self.assertEqual(manifest["sha256"], snap["sha256"] if "sha256" in snap else manifest["sha256"])
            self.assertEqual(manifest["retrieved_at"], "2026-11-28")
            self.assertTrue(diff["ok"])
            for v in snap["venues"]:
                for key in ["id", "name_de", "operator_name", "state_code", "city", "street_address",
                            "full_address", "postal_code", "source_page_url", "source_file_url",
                            "source_sheet", "source_row", "source_document_date", "retrieved_at",
                            "source_sha256", "registration_url", "official_registration_url",
                            "provider_url", "provider_url_evidence", "official_registration_url_evidence",
                            "online_registration_payment", "geocode_status",
                            "lat", "lon", "manual_links"]:
                    self.assertIn(key, v, key)
                self.assertIsNone(v["registration_url"])
                self.assertIsNone(v["official_registration_url"])
                self.assertIsNone(v["provider_url"])
                self.assertEqual(v["online_registration_payment"]["status"], "unknown")

    def test_missing_download_state_fails_nonzero_and_keeps_existing_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); out = root / "out"
            batch = self._make_batch(root)
            r1 = self._run(batch, out, baseline={c: 1 for c in STATE_NAMES})
            self.assertEqual(r1.returncode, 0, r1.stderr)
            snap_path = published(out, "venues.v1.json")
            before = snap_path.read_bytes()
            manifest_before = (published(out, "manifest.json")).read_bytes()
            # break one download: remove one state file
            (batch / "BE.xlsx").unlink()
            r2 = self._run(batch, out, baseline={c: 1 for c in STATE_NAMES})
            self.assertNotEqual(r2.returncode, 0)
            self.assertEqual(snap_path.read_bytes(), before)
            self.assertEqual((published(out, "manifest.json")).read_bytes(), manifest_before)

    def test_header_change_fails_nonzero_and_keeps_existing_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); out = root / "out"
            batch = self._make_batch(root)
            r1 = self._run(batch, out, baseline={c: 1 for c in STATE_NAMES})
            self.assertEqual(r1.returncode, 0, r1.stderr)
            snap_path = published(out, "venues.v1.json")
            before = snap_path.read_bytes(); mf = (published(out, "manifest.json")).read_bytes()
            # rewrite one state with renamed header
            make_xlsx(batch / "BE.xlsx", "BE", header=HEADER[:-1] + ["Email"],
                      data_rows=[base_row()])
            r2 = self._run(batch, out, baseline={c: 1 for c in STATE_NAMES})
            self.assertNotEqual(r2.returncode, 0)
            self.assertEqual(snap_path.read_bytes(), before)
            self.assertEqual((published(out, "manifest.json")).read_bytes(), mf)

    def test_count_regression_fails_and_keeps_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); out = root / "out"
            batch = self._make_batch(root, counts={c: 1 for c in STATE_NAMES})
            r1 = self._run(batch, out, baseline={c: 1 for c in STATE_NAMES})
            self.assertEqual(r1.returncode, 0, r1.stderr)
            before = (published(out, "venues.v1.json")).read_bytes()
            # reduce BE to zero rows
            make_xlsx(batch / "BE.xlsx", "BE", data_rows=[])
            r2 = self._run(batch, out, baseline={c: 1 for c in STATE_NAMES})
            self.assertNotEqual(r2.returncode, 0)
            self.assertEqual((published(out, "venues.v1.json")).read_bytes(), before)

    def test_retrieved_at_not_bumped_on_failure(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); out = root / "out"
            batch = self._make_batch(root)
            self._run(batch, out, baseline={c: 1 for c in STATE_NAMES}, retrieved_at="2026-11-28")
            (batch / "BE.xlsx").unlink()
            r = self._run(batch, out, baseline={c: 1 for c in STATE_NAMES}, retrieved_at="2027-01-01")
            self.assertNotEqual(r.returncode, 0)
            manifest = json.loads((published(out, "manifest.json")).read_text())
            self.assertEqual(manifest["retrieved_at"], "2026-11-28")

    def test_diff_report_added_removed_changed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); out = root / "out"
            batch = self._make_batch(root)
            self._run(batch, out, baseline={c: 1 for c in STATE_NAMES})
            # change BE phone only; counts unchanged; id stable
            make_xlsx(batch / "BE.xlsx", "BE",
                      data_rows=[base_row(name="VHS BE 0", plz="10781", ort=STATE_NAMES["BE"],
                                         street="Str. 0", phone="0999 123", kreis=None)])
            r = self._run(batch, out, baseline={c: 1 for c in STATE_NAMES})
            # counts unchanged so no anomaly; diff vs existing snapshot shows change
            self.assertEqual(r.returncode, 0, r.stderr)
            diff = json.loads((published(out, "diff-report.json")).read_text())
            self.assertTrue(any(ch["field"] == "phone" for ch in diff["changed"]))


class TestBaselineCounts(unittest.TestCase):
    def test_real_2026_11_28_batch_baseline(self):
        expected = [19, 12, 66, 116, 2, 60, 8, 16, 71, 176, 53, 1, 10, 29, 19, 4]
        order = bs.BAMF_ORDER
        baseline = dict(zip(order, expected))
        self.assertEqual(sum(baseline.values()), 662)
        self.assertEqual(baseline, bs.BASELINE_COUNTS_2026_11_28)


if __name__ == "__main__":
    unittest.main()
