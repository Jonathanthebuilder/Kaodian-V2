"""Verified per-venue evidence: exact venue_id only, no spreading, fail closed.

Covers the 2026-11-28 hand-verified evidence:
- 3 institution URLs (provider_url, NOT an online-payment claim)
- exactly 1 venue verified for BOTH online registration AND online payment
- a verified claim without the exam-registration quote OR the payment quote
  must fail the build and leave the published snapshot untouched.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import bamf_snapshot as bs  # noqa: E402
from test_bamf_snapshot import make_xlsx, base_row, STATE_NAMES  # noqa: E402

EVIDENCE_FILE = REPO / "data" / "venue-evidence.json"

BY_ID = "by-vhs-des-landkreises-ansbach-91522-crailsheimstr-1"
MV_ID = "mv-volkshochschulverband-mecklenburg-vorpommern-e-v-19061-berta-von-suttner-str-5"
NW_ID = "nw-sputnik-integrations-und-uebersetzungsdienst-siued-40595-wolfgang-doering-str-4"
NI_ID = "ni-alpha-zentrum-e-v-37081-jonaplatz-6"

BY_URL = "https://vhs-lkr-ansbach.de/Internetauftritt/cmx5f1a7d46b5201.html"
MV_URL = "https://www.vhs-verband-mv.de/impressum"
NW_URL = "https://sputnik-garath.com/"
NI_URL = "https://www.alpha-zentrum.de/pr%C3%BCfungen/einb%C3%BCrgerungstest/anmeldung/"

NI_REG_QUOTE = "Eine Online-Anmeldung ist jederzeit über unser Online-Formular möglich"
NI_PAY_QUOTE = "Bei der Online-Anmeldung zahlen Sie Prüfungsgebühr ebenfalls online"
# the two negative replacements Codex used to prove the old keyword-only check
CODEX_NEG_REG_QUOTE = "Anmeldung nur persönlich möglich"
CODEX_NEG_PAY_QUOTE = "Online-Zahlung nicht möglich"
# cross-sentence concatenation: first sentence supplies the online term, second
# supplies "möglich"; neither sentence itself affirms online registration/payment
CODEX_CROSS_REG_QUOTE = "Online-Anmeldung. Persönliche Anmeldung ist möglich."
CODEX_CROSS_PAY_QUOTE = "Online-Zahlung. Barzahlung ist möglich."
# comma fragments: the online term is before the comma, the affirmative word is
# after it; neither clause itself affirms online registration/payment
CODEX_COMMA_REG_QUOTE = "Online-Anmeldung, persönliche Anmeldung ist möglich"
CODEX_COMMA_PAY_QUOTE = "Online-Zahlung, Barzahlung ist möglich"
# dash fragments: em dash, en dash, and double hyphen are all clause boundaries
CODEX_EMDASH_REG_QUOTE = "Online-Anmeldung — persönliche Anmeldung ist möglich"
CODEX_EMDASH_PAY_QUOTE = "Online-Zahlung — Barzahlung ist möglich"
CODEX_ENDASH_REG_QUOTE = "Online-Anmeldung – persönliche Anmeldung ist möglich"
CODEX_ENDASH_PAY_QUOTE = "Online-Zahlung – Barzahlung ist möglich"
CODEX_DOUBLEHYPHEN_REG_QUOTE = "Online-Anmeldung -- persönliche Anmeldung ist möglich"
CODEX_DOUBLEHYPHEN_PAY_QUOTE = "Online-Zahlung -- Barzahlung ist möglich"


def v(vid: str, name: str, street: str = "Str. 1", plz: str = "10781", city: str = "Berlin") -> dict:
    return {
        "id": vid, "name_de": name, "operator_name": name, "state_code": vid[:2].upper(),
        "city": city, "postal_code": plz, "street_address": street,
        "full_address": f"{street}, {plz} {city}", "lat": None, "lon": None,
        "registration_url": None, "provider_url": None, "manual_links": [],
    }


def venue_set() -> list[dict]:
    """The 4 verified rows plus same-name/other-state decoys."""
    return [
        v(BY_ID, "VHS des Landkreises Ansbach", "Crailsheimstr. 1", "91522", "Ansbach"),
        v("by-vhs-des-landkreises-ansbach-91522-andere-str-2", "VHS des Landkreises Ansbach", "Andere Str. 2", "91522", "Ansbach"),
        v("by-vhs-ansbach-91522-kannenstr-16", "VHS Ansbach", "Kannenstr. 16", "91522", "Ansbach"),
        v(MV_ID, "Volkshochschulverband Mecklenburg-Vorpommern e. V.", "Berta-von-Suttner-Str. 5", "19061", "Schwerin"),
        v("th-thueringer-volkshochschulverband-e-v-07743-saalbahnhofstr-27", "Thüringer Volkshochschulverband e.V."),
        v("sn-saechsischer-volkshochschulverband-09113-bergstr-61", "Sächsischer Volkshochschulverband"),
        v(NW_ID, "Sputnik - Integrations- und Übersetzungsdienst (SIÜD", "Wolfgang-Döring-Str. 4", "40595", "Düsseldorf"),
        v("nw-sputnik-anderer-40210-other-1", "Sputnik - Integrations- und Übersetzungsdienst (SIÜD", "Other 1", "40210", "Düsseldorf"),
        v(NI_ID, "Alpha-Zentrum e.V.", "Jonaplatz 6", "37081", "Göttingen"),
        v("ni-alpha-zentrum-e-v-37081-andere-str-9", "Alpha-Zentrum e.V.", "Andere Str. 9", "37081", "Göttingen"),
        v("ni-inlingua-goettingen-37073-other-2", "inlingua Göttingen", "Other 2", "37073", "Göttingen"),
    ]


class TestApplyVerifiedEvidence(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(EVIDENCE_FILE.read_text(encoding="utf-8"))
        self.venues = bs.apply_venue_evidence(venue_set(), self.doc)
        self.by_id = {x["id"]: x for x in self.venues}

    def test_three_provider_urls_map_to_exact_rows_only(self):
        self.assertEqual(set(self.doc["venues"]), {BY_ID, MV_ID, NW_ID, NI_ID},
                         "evidence file must explicitly list only the 4 verified venues")
        self.assertEqual(self.by_id[BY_ID]["provider_url"], BY_URL)
        self.assertEqual(self.by_id[MV_ID]["provider_url"], MV_URL)
        self.assertEqual(self.by_id[NW_ID]["provider_url"], NW_URL)
        for vid in [NI_ID, "by-vhs-des-landkreises-ansbach-91522-andere-str-2",
                    "by-vhs-ansbach-91522-kannenstr-16",
                    "th-thueringer-volkshochschulverband-e-v-07743-saalbahnhofstr-27",
                    "sn-saechsischer-volkshochschulverband-09113-bergstr-61",
                    "nw-sputnik-anderer-40210-other-1",
                    "ni-alpha-zentrum-e-v-37081-andere-str-9",
                    "ni-inlingua-goettingen-37073-other-2"]:
            self.assertIsNone(self.by_id[vid]["provider_url"], vid)
            self.assertIsNone(self.by_id[vid]["provider_url_evidence"], vid)

    def test_provider_urls_are_not_online_payment_claims(self):
        for vid, url in [(BY_ID, BY_URL), (MV_ID, MV_URL), (NW_ID, NW_URL)]:
            vv = self.by_id[vid]
            self.assertEqual(vv["provider_url"], url)
            self.assertEqual(vv["online_registration_payment"]["status"], "unknown", vid)
            self.assertIsNone(vv["official_registration_url"], vid)
            self.assertIsNone(vv["registration_url"], vid)
            self.assertEqual(vv["online_registration_payment"]["registration_quotes"], [])
            self.assertEqual(vv["online_registration_payment"]["payment_quotes"], [])

    def test_only_explicit_alpha_venue_is_verified_for_registration_and_payment(self):
        alpha = self.by_id[NI_ID]
        self.assertEqual(alpha["official_registration_url"], NI_URL)
        self.assertEqual(alpha["registration_url"], NI_URL)
        self.assertEqual(alpha["online_registration_payment"]["status"], "verified")
        self.assertEqual(alpha["online_registration_payment"]["registration_evidence_url"], NI_URL)
        self.assertEqual(alpha["online_registration_payment"]["payment_evidence_url"], NI_URL)
        self.assertEqual(alpha["online_registration_payment"]["registration_quotes"], [NI_REG_QUOTE])
        self.assertEqual(alpha["online_registration_payment"]["payment_quotes"], [NI_PAY_QUOTE])
        self.assertEqual(alpha["online_registration_payment"]["verified_at"], "2026-11-28")
        verified = [x["id"] for x in self.venues
                    if x["online_registration_payment"]["status"] == "verified"]
        self.assertEqual(verified, [NI_ID])

    def test_quotes_are_preserved_verbatim(self):
        ev = self.by_id[NI_ID]["online_registration_payment"]
        self.assertIn(NI_REG_QUOTE, ev["registration_quotes"])
        self.assertIn(NI_PAY_QUOTE, ev["payment_quotes"])
        by_ev = self.by_id[BY_ID]["provider_url_evidence"]
        self.assertEqual(by_ev["quotes"], ["Volkshochschule des Landkreises Ansbach", "Crailsheimstr. 1"])
        self.assertEqual(by_ev["verified_at"], "2026-11-28")
        self.assertTrue(by_ev["why_url_belongs"])

    def test_rows_without_evidence_are_unknown_not_unsupported(self):
        # unknown ids in a document fail; use an empty document for neutral rows
        neutral = bs.apply_venue_evidence([v("be-ohne-evidenz-10781-x-1", "Ohne Evidenz")],
                                          {"schema_version": "v1", "venues": {}})
        row = neutral[0]
        self.assertIsNone(row["provider_url"])
        self.assertIsNone(row["official_registration_url"])
        self.assertEqual(row["online_registration_payment"]["status"], "unknown")
        self.assertEqual(row["online_registration_payment"]["registration_quotes"], [])


class TestEvidenceValidationFailsClosed(unittest.TestCase):
    def _doc(self, entry):
        return {"schema_version": "v1", "venues": {NI_ID: entry}}

    def _verified_entry(self, **over):
        entry = {
            "provider_url": None,
            "official_registration_url": {
                "url": NI_URL, "quotes": [NI_REG_QUOTE, NI_PAY_QUOTE],
                "verified_at": "2026-11-28", "why_url_belongs": "Alpha Göttingen EBT page.",
            },
            "online_registration_payment": {
                "status": "verified",
                "registration_evidence_url": NI_URL, "payment_evidence_url": NI_URL,
                "registration_quotes": [NI_REG_QUOTE], "payment_quotes": [NI_PAY_QUOTE],
                "verified_at": "2026-11-28", "why_url_belongs": "Only this venue_id.",
            },
        }
        entry.update(over)
        return entry

    def test_missing_registration_quote_fails(self):
        entry = self._verified_entry()
        entry["online_registration_payment"]["registration_quotes"] = []
        with self.assertRaises(bs.SourceValidationError):
            bs.apply_venue_evidence(venue_set(), self._doc(entry))

    def test_missing_payment_quote_fails(self):
        entry = self._verified_entry()
        entry["online_registration_payment"]["payment_quotes"] = []
        with self.assertRaises(bs.SourceValidationError):
            bs.apply_venue_evidence(venue_set(), self._doc(entry))

    def test_codex_negative_registration_quote_fails(self):
        entry = self._verified_entry()
        entry["online_registration_payment"]["registration_quotes"] = [CODEX_NEG_REG_QUOTE]
        with self.assertRaises(bs.SourceValidationError) as ctx:
            bs.apply_venue_evidence(venue_set(), self._doc(entry))
        self.assertIn("negative or restrictive", str(ctx.exception))

    def test_codex_negative_payment_quote_fails(self):
        entry = self._verified_entry()
        entry["online_registration_payment"]["payment_quotes"] = [CODEX_NEG_PAY_QUOTE]
        with self.assertRaises(bs.SourceValidationError) as ctx:
            bs.apply_venue_evidence(venue_set(), self._doc(entry))
        self.assertIn("negative or restrictive", str(ctx.exception))

    def test_codex_cross_sentence_registration_quote_fails(self):
        entry = self._verified_entry()
        entry["online_registration_payment"]["registration_quotes"] = [CODEX_CROSS_REG_QUOTE]
        with self.assertRaises(bs.SourceValidationError) as ctx:
            bs.apply_venue_evidence(venue_set(), self._doc(entry))
        self.assertIn("ONE complete sentence", str(ctx.exception))

    def test_codex_cross_sentence_payment_quote_fails(self):
        entry = self._verified_entry()
        entry["online_registration_payment"]["payment_quotes"] = [CODEX_CROSS_PAY_QUOTE]
        with self.assertRaises(bs.SourceValidationError) as ctx:
            bs.apply_venue_evidence(venue_set(), self._doc(entry))
        self.assertIn("ONE complete sentence", str(ctx.exception))

    def test_codex_comma_fragment_quotes_fail(self):
        for field, quote in [
            ("registration_quotes", CODEX_COMMA_REG_QUOTE),
            ("payment_quotes", CODEX_COMMA_PAY_QUOTE),
        ]:
            entry = self._verified_entry()
            entry["online_registration_payment"][field] = [quote]
            with self.assertRaises(bs.SourceValidationError, msg=quote) as ctx:
                bs.apply_venue_evidence(venue_set(), self._doc(entry))
            self.assertIn("ONE complete sentence", str(ctx.exception))

    def test_codex_dash_fragment_quotes_fail(self):
        for field, quote in [
            ("registration_quotes", CODEX_EMDASH_REG_QUOTE),
            ("payment_quotes", CODEX_EMDASH_PAY_QUOTE),
            ("registration_quotes", CODEX_ENDASH_REG_QUOTE),
            ("payment_quotes", CODEX_ENDASH_PAY_QUOTE),
            ("registration_quotes", CODEX_DOUBLEHYPHEN_REG_QUOTE),
            ("payment_quotes", CODEX_DOUBLEHYPHEN_PAY_QUOTE),
        ]:
            entry = self._verified_entry()
            entry["online_registration_payment"][field] = [quote]
            with self.assertRaises(bs.SourceValidationError, msg=quote) as ctx:
                bs.apply_venue_evidence(venue_set(), self._doc(entry))
            self.assertIn("ONE complete sentence", str(ctx.exception))

    def test_restrictive_in_person_or_cash_quotes_still_fail(self):
        for field, quote in [
            ("registration_quotes", "Online-Anmeldung ist nur vor Ort möglich."),
            ("registration_quotes", "Online-Anmeldung ist ausschließlich persönlich möglich."),
            ("payment_quotes", "Online-Zahlung ist nur Barzahlung möglich."),
            ("payment_quotes", "Online-Zahlung ist nur mit Bargeld möglich."),
        ]:
            entry = self._verified_entry()
            entry["online_registration_payment"][field] = [quote]
            with self.assertRaises(bs.SourceValidationError, msg=quote):
                bs.apply_venue_evidence(venue_set(), self._doc(entry))

    def test_bare_mentions_without_affirmation_fail(self):
        for field, quotes in [
            ("registration_quotes", ["Anmeldung und Online-Formular"]),
            ("registration_quotes", ["Online-Anmeldung"]),
            ("registration_quotes", ["Online-Formular", "Anmeldung möglich"]),
            ("payment_quotes", ["Online-Zahlung"]),
            ("payment_quotes", ["Online und Prüfungsgebühr"]),
            ("payment_quotes", ["Online", "Zahlung möglich"]),
        ]:
            entry = self._verified_entry()
            entry["online_registration_payment"][field] = quotes
            with self.assertRaises(bs.SourceValidationError, msg=str(quotes)):
                bs.apply_venue_evidence(venue_set(), self._doc(entry))

    def test_alpha_affirmative_quotes_still_pass(self):
        entry = self._verified_entry()
        out = bs.apply_venue_evidence(venue_set(), self._doc(entry))
        alpha = next(x for x in out if x["id"] == NI_ID)
        self.assertEqual(alpha["online_registration_payment"]["status"], "verified")
        self.assertEqual(alpha["online_registration_payment"]["registration_quotes"], [NI_REG_QUOTE])
        self.assertEqual(alpha["online_registration_payment"]["payment_quotes"], [NI_PAY_QUOTE])

    def test_verified_without_official_registration_url_fails(self):
        entry = self._verified_entry(official_registration_url=None)
        with self.assertRaises(bs.SourceValidationError):
            bs.apply_venue_evidence(venue_set(), self._doc(entry))

    def test_unknown_cannot_carry_verified_urls_or_quotes(self):
        entry = self._verified_entry()
        entry["online_registration_payment"] = {
            "status": "unknown", "registration_evidence_url": NI_URL,
            "registration_quotes": [NI_REG_QUOTE],
        }
        with self.assertRaises(bs.SourceValidationError):
            bs.apply_venue_evidence(venue_set(), self._doc(entry))

    def test_bad_status_fails(self):
        entry = self._verified_entry()
        entry["online_registration_payment"]["status"] = "unsupported"
        with self.assertRaises(bs.SourceValidationError):
            bs.apply_venue_evidence(venue_set(), self._doc(entry))

    def test_non_https_url_fails(self):
        entry = self._verified_entry(provider_url={
            "url": "http://example.org", "quotes": ["Example"],
            "verified_at": "2026-11-28", "why_url_belongs": "x",
        })
        with self.assertRaises(bs.SourceValidationError):
            bs.apply_venue_evidence(venue_set(), self._doc(entry))

    def test_unknown_venue_id_fails_instead_of_spreading(self):
        doc = {"schema_version": "v1", "venues": {
            "ni-alpha-zentrum-e-v-99999-wildcard": self._verified_entry()
        }}
        with self.assertRaises(bs.SourceValidationError):
            bs.apply_venue_evidence(venue_set(), doc)

    def test_pattern_like_venue_id_fails(self):
        doc = {"schema_version": "v1", "venues": {"ni-alpha-*": {"online_registration_payment": {"status": "unknown"}}}}
        with self.assertRaises(bs.SourceValidationError):
            bs.apply_venue_evidence(venue_set(), doc)


def published(out: Path, name: str) -> Path:
    ptr = json.loads((Path(out) / "CURRENT.json").read_text())
    return Path(out) / ptr["group"] / name


class TestCliEvidence(unittest.TestCase):
    def _make_batch(self, root: Path):
        batch = root / "batch"
        batch.mkdir(parents=True)
        for code in STATE_NAMES:
            make_xlsx(batch / f"{code}.xlsx", code,
                      data_rows=[base_row(name=f"VHS {code} 0", kreis=None)])
        return batch

    def _run(self, batch: Path, out: Path, evidence: Path):
        return subprocess.run([
            sys.executable, str(REPO / "scripts" / "update_data.py"),
            "--offline-dir", str(batch), "--output-dir", str(out),
            "--retrieved-at", "2026-11-28", "--no-geocode",
            "--venue-evidence", str(evidence),
            "--baseline-counts", json.dumps({c: 1 for c in STATE_NAMES}),
        ], capture_output=True, text=True)

    def test_build_fails_and_keeps_published_snapshot_when_quote_missing(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); out = root / "out"
            batch = self._make_batch(root)
            empty = root / "empty.json"
            empty.write_text(json.dumps({"schema_version": "v1", "venues": {}}), encoding="utf-8")
            ok = self._run(batch, out, empty)
            self.assertEqual(ok.returncode, 0, ok.stderr + ok.stdout)
            snap_path = published(out, "venues.v1.json")
            before = snap_path.read_bytes()
            pointer_before = (out / "CURRENT.json").read_bytes()
            self.assertFalse(any(v["online_registration_payment"]["status"] == "verified"
                                 for v in json.loads(before)["venues"]))

            # BE synthetic venue id, verified without the payment quote -> must fail
            vid = bs.make_id("BE", "VHS BE 0", "10781", "Hauptstr. 1")
            bad = root / "bad.json"
            bad.write_text(json.dumps({
                "schema_version": "v1",
                "venues": {vid: {
                    "provider_url": None,
                    "official_registration_url": {
                        "url": "https://example.org/anmeldung",
                        "quotes": ["Online-Anmeldung möglich"],
                        "verified_at": "2026-11-28", "why_url_belongs": "x",
                    },
                    "online_registration_payment": {
                        "status": "verified",
                        "registration_evidence_url": "https://example.org/anmeldung",
                        "payment_evidence_url": "https://example.org/anmeldung",
                        "registration_quotes": ["Online-Anmeldung möglich"],
                        "payment_quotes": [],
                        "verified_at": "2026-11-28", "why_url_belongs": "x",
                    },
                }},
            }), encoding="utf-8")
            bad_run = self._run(batch, out, bad)
            self.assertNotEqual(bad_run.returncode, 0)
            self.assertIn("online_registration_payment", bad_run.stderr)
            self.assertEqual(snap_path.read_bytes(), before, "published snapshot must stay byte-identical")
            self.assertEqual((out / "CURRENT.json").read_bytes(), pointer_before)

    def test_codex_negative_quotes_fail_build_and_keep_published_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); out = root / "out"
            batch = self._make_batch(root)
            empty = root / "empty.json"
            empty.write_text(json.dumps({"schema_version": "v1", "venues": {}}), encoding="utf-8")
            ok = self._run(batch, out, empty)
            self.assertEqual(ok.returncode, 0, ok.stderr + ok.stdout)
            snap_path = published(out, "venues.v1.json")
            before = snap_path.read_bytes()
            pointer_before = (out / "CURRENT.json").read_bytes()

            vid = bs.make_id("BE", "VHS BE 0", "10781", "Hauptstr. 1")
            cases = [
                ("negative-registration", [CODEX_NEG_REG_QUOTE], [NI_PAY_QUOTE]),
                ("negative-payment", [NI_REG_QUOTE], [CODEX_NEG_PAY_QUOTE]),
            ]
            for name, reg_quotes, pay_quotes in cases:
                ev = root / f"{name}.json"
                ev.write_text(json.dumps({
                    "schema_version": "v1",
                    "venues": {vid: {
                        "provider_url": None,
                        "official_registration_url": {
                            "url": "https://example.org/anmeldung",
                            "quotes": reg_quotes + pay_quotes,
                            "verified_at": "2026-11-28", "why_url_belongs": "x",
                        },
                        "online_registration_payment": {
                            "status": "verified",
                            "registration_evidence_url": "https://example.org/anmeldung",
                            "payment_evidence_url": "https://example.org/anmeldung",
                            "registration_quotes": reg_quotes,
                            "payment_quotes": pay_quotes,
                            "verified_at": "2026-11-28", "why_url_belongs": "x",
                        },
                    }},
                }), encoding="utf-8")
                r = self._run(batch, out, ev)
                self.assertNotEqual(r.returncode, 0, f"{name} must fail the build")
                self.assertIn("online_registration_payment", r.stderr, name)
                self.assertEqual(snap_path.read_bytes(), before,
                                 f"{name}: published snapshot must stay byte-identical")
                self.assertEqual((out / "CURRENT.json").read_bytes(), pointer_before,
                                 f"{name}: pointer must stay unchanged")

    def test_codex_cross_sentence_quotes_fail_build_with_exit_1_and_keep_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); out = root / "out"
            batch = self._make_batch(root)
            empty = root / "empty.json"
            empty.write_text(json.dumps({"schema_version": "v1", "venues": {}}), encoding="utf-8")
            ok = self._run(batch, out, empty)
            self.assertEqual(ok.returncode, 0, ok.stderr + ok.stdout)
            snap_path = published(out, "venues.v1.json")
            before = snap_path.read_bytes()
            pointer_before = (out / "CURRENT.json").read_bytes()

            vid = bs.make_id("BE", "VHS BE 0", "10781", "Hauptstr. 1")
            cases = [
                ("cross-registration", [CODEX_CROSS_REG_QUOTE], [NI_PAY_QUOTE]),
                ("cross-payment", [NI_REG_QUOTE], [CODEX_CROSS_PAY_QUOTE]),
            ]
            for name, reg_quotes, pay_quotes in cases:
                ev = root / f"{name}.json"
                ev.write_text(json.dumps({
                    "schema_version": "v1",
                    "venues": {vid: {
                        "provider_url": None,
                        "official_registration_url": {
                            "url": "https://example.org/anmeldung",
                            "quotes": reg_quotes + pay_quotes,
                            "verified_at": "2026-11-28", "why_url_belongs": "x",
                        },
                        "online_registration_payment": {
                            "status": "verified",
                            "registration_evidence_url": "https://example.org/anmeldung",
                            "payment_evidence_url": "https://example.org/anmeldung",
                            "registration_quotes": reg_quotes,
                            "payment_quotes": pay_quotes,
                            "verified_at": "2026-11-28", "why_url_belongs": "x",
                        },
                    }},
                }), encoding="utf-8")
                r = self._run(batch, out, ev)
                self.assertEqual(r.returncode, 1, f"{name} must exit 1: {r.stderr}")
                self.assertIn("ONE complete sentence", r.stderr, name)
                self.assertEqual(snap_path.read_bytes(), before,
                                 f"{name}: published snapshot must stay byte-identical")
                self.assertEqual((out / "CURRENT.json").read_bytes(), pointer_before,
                                 f"{name}: pointer must stay unchanged")

    def test_codex_comma_fragment_quotes_fail_full_build_and_keep_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); out = root / "out"
            batch = self._make_batch(root)
            empty = root / "empty.json"
            empty.write_text(json.dumps({"schema_version": "v1", "venues": {}}), encoding="utf-8")
            ok = self._run(batch, out, empty)
            self.assertEqual(ok.returncode, 0, ok.stderr + ok.stdout)
            snap_path = published(out, "venues.v1.json")
            before = snap_path.read_bytes()
            pointer_before = (out / "CURRENT.json").read_bytes()

            vid = bs.make_id("BE", "VHS BE 0", "10781", "Hauptstr. 1")
            cases = [
                ("comma-registration", [CODEX_COMMA_REG_QUOTE], [NI_PAY_QUOTE]),
                ("comma-payment", [NI_REG_QUOTE], [CODEX_COMMA_PAY_QUOTE]),
            ]
            for name, reg_quotes, pay_quotes in cases:
                ev = root / f"{name}.json"
                ev.write_text(json.dumps({
                    "schema_version": "v1",
                    "venues": {vid: {
                        "provider_url": None,
                        "official_registration_url": {
                            "url": "https://example.org/anmeldung",
                            "quotes": reg_quotes + pay_quotes,
                            "verified_at": "2026-11-28", "why_url_belongs": "x",
                        },
                        "online_registration_payment": {
                            "status": "verified",
                            "registration_evidence_url": "https://example.org/anmeldung",
                            "payment_evidence_url": "https://example.org/anmeldung",
                            "registration_quotes": reg_quotes,
                            "payment_quotes": pay_quotes,
                            "verified_at": "2026-11-28", "why_url_belongs": "x",
                        },
                    }},
                }), encoding="utf-8")
                r = self._run(batch, out, ev)
                self.assertEqual(r.returncode, 1, f"{name} must exit 1: {r.stderr}")
                self.assertIn("ONE complete sentence", r.stderr, name)
                self.assertEqual(snap_path.read_bytes(), before,
                                 f"{name}: published snapshot must stay byte-identical")
                self.assertEqual((out / "CURRENT.json").read_bytes(), pointer_before,
                                 f"{name}: pointer must stay unchanged")

    def test_codex_dash_fragment_quotes_fail_full_build_and_keep_snapshot(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); out = root / "out"
            batch = self._make_batch(root)
            empty = root / "empty.json"
            empty.write_text(json.dumps({"schema_version": "v1", "venues": {}}), encoding="utf-8")
            ok = self._run(batch, out, empty)
            self.assertEqual(ok.returncode, 0, ok.stderr + ok.stdout)
            snap_path = published(out, "venues.v1.json")
            before = snap_path.read_bytes()
            pointer_before = (out / "CURRENT.json").read_bytes()

            vid = bs.make_id("BE", "VHS BE 0", "10781", "Hauptstr. 1")
            cases = [
                ("emdash-registration", [CODEX_EMDASH_REG_QUOTE], [NI_PAY_QUOTE]),
                ("emdash-payment", [NI_REG_QUOTE], [CODEX_EMDASH_PAY_QUOTE]),
                ("endash-registration", [CODEX_ENDASH_REG_QUOTE], [NI_PAY_QUOTE]),
                ("endash-payment", [NI_REG_QUOTE], [CODEX_ENDASH_PAY_QUOTE]),
                ("doublehyphen-registration", [CODEX_DOUBLEHYPHEN_REG_QUOTE], [NI_PAY_QUOTE]),
                ("doublehyphen-payment", [NI_REG_QUOTE], [CODEX_DOUBLEHYPHEN_PAY_QUOTE]),
            ]
            for name, reg_quotes, pay_quotes in cases:
                ev = root / f"{name}.json"
                ev.write_text(json.dumps({
                    "schema_version": "v1",
                    "venues": {vid: {
                        "provider_url": None,
                        "official_registration_url": {
                            "url": "https://example.org/anmeldung",
                            "quotes": reg_quotes + pay_quotes,
                            "verified_at": "2026-11-28", "why_url_belongs": "x",
                        },
                        "online_registration_payment": {
                            "status": "verified",
                            "registration_evidence_url": "https://example.org/anmeldung",
                            "payment_evidence_url": "https://example.org/anmeldung",
                            "registration_quotes": reg_quotes,
                            "payment_quotes": pay_quotes,
                            "verified_at": "2026-11-28", "why_url_belongs": "x",
                        },
                    }},
                }), encoding="utf-8")
                r = self._run(batch, out, ev)
                self.assertEqual(r.returncode, 1, f"{name} must exit 1: {r.stderr}")
                self.assertIn("ONE complete sentence", r.stderr, name)
                self.assertEqual(snap_path.read_bytes(), before,
                                 f"{name}: published snapshot must stay byte-identical")
                self.assertEqual((out / "CURRENT.json").read_bytes(), pointer_before,
                                 f"{name}: pointer must stay unchanged")

    def test_good_evidence_attaches_to_named_venue_only(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); out = root / "out"
            batch = self._make_batch(root)
            vid = bs.make_id("BE", "VHS BE 0", "10781", "Hauptstr. 1")
            ev = root / "ev.json"
            ev.write_text(json.dumps({
                "schema_version": "v1",
                "venues": {vid: {
                    "provider_url": {
                        "url": "https://example.org/",
                        "quotes": ["VHS BE 0"], "verified_at": "2026-11-28",
                        "why_url_belongs": "names this institution",
                    },
                    "official_registration_url": None,
                    "online_registration_payment": {"status": "unknown"},
                }},
            }), encoding="utf-8")
            r = self._run(batch, out, ev)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            snap = json.loads(published(out, "venues.v1.json").read_text())
            by_id = {x["id"]: x for x in snap["venues"]}
            self.assertEqual(by_id[vid]["provider_url"], "https://example.org/")
            self.assertEqual(by_id[vid]["provider_url_evidence"]["quotes"], ["VHS BE 0"])
            self.assertEqual(by_id[vid]["online_registration_payment"]["status"], "unknown")
            others = [x for x in snap["venues"] if x["id"] != vid]
            self.assertTrue(others)
            for x in others:
                self.assertIsNone(x["provider_url"])
                self.assertEqual(x["online_registration_payment"]["status"], "unknown")


if __name__ == "__main__":
    unittest.main()
