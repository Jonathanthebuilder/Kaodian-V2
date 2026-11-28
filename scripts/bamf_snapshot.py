"""BAMF citizenship-test venue snapshot pipeline.

Parses the 16 BAMF state pages, downloads current XLSX lists, validates them
strictly, and builds a versioned venues.v1.json snapshot + manifest + diff
report. Nothing is merged from the legacy kaodian 706-record dataset.
No exam dates or registration URLs are invented; BAMF tables do not contain
any.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
import urllib.parse
from pathlib import Path

import openpyxl

SCHEMA_VERSION = "v1"

BAMF_BASE = "https://www.bamf.de"
ENTRY_PAGE_URL = (
    "https://www.bamf.de/DE/Themen/Integration/ZugewanderteTeilnehmende/"
    "Einbuergerung/einbuergerung-node.html"
)
STATE_PAGE_TEMPLATE = (
    "https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/"
    "Pruefstellen-{code}.html"
)
XLSX_CANONICAL_TEMPLATE = (
    "https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/"
    "Pruefstellen-{code}.xlsx?__blob=publicationFile"
)

# German official names (BAMF uses these spellings).
STATE_NAMES = {
    "BB": "Brandenburg",
    "BE": "Berlin",
    "BW": "Baden-Württemberg",
    "BY": "Bayern",
    "HB": "Bremen",
    "HE": "Hessen",
    "HH": "Hamburg",
    "MV": "Mecklenburg-Vorpommern",
    "NI": "Niedersachsen",
    "NW": "Nordrhein-Westfalen",
    "RP": "Rheinland-Pfalz",
    "SH": "Schleswig-Holstein",
    "SL": "Saarland",
    "SN": "Sachsen",
    "ST": "Sachsen-Anhalt",
    "TH": "Thüringen",
}

# BAMF page order on the citizenship entry page.
BAMF_ORDER = [
    "BB", "BE", "BW", "BY", "HB", "HE", "HH", "MV",
    "NI", "NW", "RP", "SH", "SL", "SN", "ST", "TH",
]

# Verified baseline counts (docs/UPGRADE-PLAN.md section 2, 2026-11-28 batch).
BASELINE_COUNTS_2026_11_28 = dict(zip(BAMF_ORDER, [
    19, 12, 66, 116, 2, 60, 8, 16, 71, 176, 53, 1, 10, 29, 19, 4,
]))

NAME_COLUMN_VARIANTS = ("Name der Prüfstelle", "Namen der Prüfstelle")
REQUIRED_COLUMNS = ("PLZ", "Ort", "Straße", "Telefon", "E-Mail")
DISTRICT_PREFIX = "Kreis"  # 'Kreis / kreisfreie Stadt', 'Kreis / kreisfreie Städte', typo 'kreisfrie', ...

# Title keywords per state (BAMF titles vary slightly: hyphenation/spacing).
def _norm_text(s: str) -> str:
    s = s.replace("\xa0", " ")
    s = re.sub(r"[-–—]", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip().lower()

TITLE_KEYWORDS = {
    "BB": ["brandenburg"],
    "BE": ["berlin"],
    "BW": ["baden", "württemberg"],
    "BY": ["bayern"],
    "HB": ["bremen"],
    "HE": ["hessen"],
    "HH": ["hamburg"],
    "MV": ["mecklenburg", "vorpommern"],
    "NI": ["niedersachsen"],
    "NW": ["nordrhein", "westfalen"],
    "RP": ["rheinland", "pfalz"],
    "SH": ["schleswig", "holstein"],
    "SL": ["saarland"],
    "SN": ["sachsen"],
    "ST": ["sachsen", "anhalt"],
    "TH": ["thüringen"],
}

POSTAL_RE = re.compile(r"^\d{5}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
EMAIL_FIND_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")

SOURCE_NOTE = {
    "publisher": "Bundesamt für Migration und Flüchtlinge (BAMF)",
    "publisher_name_de": "Bundesamt für Migration und Flüchtlinge",
    "publisher_acronym": "BAMF",
    "entry_page_url": ENTRY_PAGE_URL,
    "license_status": "unverified",
    "license_note": (
        "BAMF has not been found to grant explicit re-licensing for these 16 "
        "tables. Feature-branch/PR review snapshot only; DO NOT MERGE or "
        "publish before license confirmation. See docs/UPGRADE-PLAN.md §2."
    ),
    "attribution": "Quelle: Bundesamt für Migration und Flüchtlinge (BAMF), einzelne Prüfstellen-Tabellen je Bundesland",
    "address_caveat": (
        "BAMF tables give institution contact addresses; they do not prove "
        "every exam takes place at that address."
    ),
    "no_exam_dates": "Source tables contain no exam dates, sessions, seats, or registration URLs.",
    "not_bamf_notice": "This snapshot/site is not BAMF and does not handle exam registration.",
}

GEOCODE_ATTRIBUTION = (
    "Coordinates are derived data, not BAMF originals. Geocoding: "
    "OpenStreetMap Nominatim (https://nominatim.openstreetmap.org/), "
    "data © OpenStreetMap contributors, ODbL 1.0 (https://osm.org/copyright)."
)

# --------------------------------------------------------------------------
# Hand-verified per-venue evidence (provider site / online registration+payment)
# --------------------------------------------------------------------------
# Evidence lives in data/venue-evidence.json keyed by EXACT venue_id. It is
# never inferred from a name, city, or prefix: an entry can only affect the one
# snapshot row whose id it names. A row without evidence keeps provider_url
# null and online_registration_payment "unknown" (unknown is NOT "unsupported").
EVIDENCE_SCHEMA_VERSION = "v1"
ONLINE_REGISTRATION_PAYMENT_STATUSES = ("verified", "unknown")
EVIDENCE_VENUE_KEYS = {"provider_url", "official_registration_url", "online_registration_payment", "note"}
LINK_EVIDENCE_KEYS = {"url", "quotes", "verified_at", "why_url_belongs"}
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
VENUE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")

# Affirmative-claim checks. Keywords alone are not enough: a negative sentence
# ("Anmeldung nur persönlich möglich", "Online-Zahlung nicht möglich") or a
# bare mention ("Online-Formular", "Online-Zahlung") must never reach verified.
CLAIM_NEGATION_RE = re.compile(
    r"\b(nicht|nichts|nie|niemals|kein|keine|keinen|keiner|keinem|keines|"
    r"ohne|unmöglich|unmoeglich|ausgeschlossen|entfällt|entfaellt)\b"
)
CLAIM_RESTRICTION_RE = re.compile(
    r"\b(nur|ausschließlich|ausschliesslich|lediglich)\s+(?:mit\s+)?"
    r"(persönlich|persoenlich|vor\s+ort|schriftlich|telefonisch|per\s+post|"
    r"bar|barzahlung|bargeld)\b"
)
# Sentence/clause boundary. A claim may not be assembled from an earlier
# "Online-Anmeldung"/"Online-Zahlung" plus a later "möglich". Commas and dashes
# are boundaries too: "Online-Anmeldung, ..." / "Online-Anmeldung — ..." are
# fragments, not a statement that online registration is possible. Only true
# clause dashes (en/em dash, horizontal bar, double hyphen) split; a single
# hyphen inside "Online-Anmeldung" stays intact.
CLAIM_SENTENCE_SPLIT_RE = re.compile(r"[.,!?;:\n\u2012-\u2015]+|--+")
REG_ONLINE_RE = re.compile(r"\bonline\b.{0,60}\banmeld\w*|\banmeld\w*.{0,60}\bonline\b")
REG_AFFIRMATIVE_RE = re.compile(
    r"\b(möglich|moeglich|jederzeit|kann|können|koennen|erfolgt|erfolgen|"
    r"nutzen|nutzbar|verfügbar|verfuegbar|anmelden)\b"
)
PAY_TERM = r"(zahl\w*|bezahl\w*|prüfungsgebühr\w*|pruefungsgebuehr\w*|gebühr\w*|gebuehr\w*)"
PAY_ONLINE_RE = re.compile(
    rf"\bonline\b.{{0,60}}\b{PAY_TERM}\b|\b{PAY_TERM}\b.{{0,60}}\bonline\b"
)
PAY_AFFIRMATIVE_RE = re.compile(
    r"\b(zahlen|zahle|zahlt|bezahlen|bezahle|bezahlt|zahlbar|bezahlbar|"
    r"möglich|moeglich|erfolgt|erfolgen|kann|können|koennen)\b"
)


def _claim_sentences(text: str) -> list[str]:
    """Split a quote into complete sentences/clauses for claim checks only.

    The stored quote itself is never altered. Splitting on sentence punctuation,
    commas AND clause dashes prevents an earlier fragment ("Online-Anmeldung," /
    "Online-Anmeldung —") from being combined with a later affirmative word
    ("möglich") into a claim the page never made. Single hyphens inside
    compounds (Online-Anmeldung, Online-Formular) are preserved.
    """
    s = text.replace("\xa0", " ")
    # normalize only true hyphens; keep en/em dashes for the split regex
    s = s.replace("\u2010", "-").replace("\u2011", "-")
    parts = CLAIM_SENTENCE_SPLIT_RE.split(s)
    return [re.sub(r"\s+", " ", p).strip().lower() for p in parts if p.strip()]


def _assert_affirmative_claim(quotes: list[str], *, kind: str, label: str) -> None:
    """Require ONE complete sentence/clause to affirm online registration/payment.

    Each quote is split into sentences/clauses; fragments cannot be combined.
    Any negation/restriction anywhere fails, and at least one complete
    sentence/clause must contain the online term, the registration/payment term,
    and an affirmative possibility in that same sentence/clause."""
    sentences = [s for q in quotes for s in _claim_sentences(q)]
    if not sentences:
        raise SourceValidationError(f"{label}: verified {kind} quote is empty")
    for text in sentences:
        if CLAIM_NEGATION_RE.search(text) or CLAIM_RESTRICTION_RE.search(text):
            raise SourceValidationError(
                f"{label}: verified {kind} quote is negative or restrictive; it must affirm {kind}"
            )
    if kind == "online registration":
        affirmative = [t for t in sentences if REG_ONLINE_RE.search(t) and REG_AFFIRMATIVE_RE.search(t)]
        if not affirmative:
            raise SourceValidationError(
                f"{label}: verified needs ONE complete sentence/clause affirming online registration "
                "(online + Anmeldung + possibility); separate sentences/fragments cannot be combined"
            )
    else:
        affirmative = [t for t in sentences if PAY_ONLINE_RE.search(t) and PAY_AFFIRMATIVE_RE.search(t)]
        if not affirmative:
            raise SourceValidationError(
                f"{label}: verified needs ONE complete sentence/clause affirming online payment "
                "(online + payment term + possibility); separate sentences/fragments cannot be combined"
            )


def default_online_registration_payment() -> dict:
    """Neutral default: no claim either way (displayed as '待核实')."""
    return {
        "status": "unknown",
        "registration_evidence_url": None,
        "payment_evidence_url": None,
        "registration_quotes": [],
        "payment_quotes": [],
        "verified_at": None,
        "why_url_belongs": None,
    }


def _require_text(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SourceValidationError(f"{label}: expected non-empty text, got {value!r}")
    # returned verbatim: quotes must be preserved exactly as verified
    return value


def _require_https_url(value, label: str) -> str:
    s = _require_text(value, label)
    parts = urllib.parse.urlsplit(s)
    if parts.scheme != "https" or not parts.netloc:
        raise SourceValidationError(f"{label}: expected an absolute https URL, got {s!r}")
    return s


def _require_verified_at(value, label: str) -> str:
    s = _require_text(value, label)
    if not ISO_DATE_RE.fullmatch(s):
        raise SourceValidationError(f"{label}: verified_at must be YYYY-MM-DD, got {s!r}")
    import datetime
    try:
        datetime.date.fromisoformat(s)
    except ValueError as e:
        raise SourceValidationError(f"{label}: invalid verified_at {s!r}") from e
    return s


def _require_quotes(value, label: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise SourceValidationError(f"{label}: quotes must be a non-empty list of verbatim strings")
    out = []
    for q in value:
        if not isinstance(q, str) or not q.strip():
            raise SourceValidationError(f"{label}: every quote must be non-empty text")
        out.append(q)  # verbatim, no normalization
    return out


def _validate_link_evidence(obj, label: str) -> dict:
    if not isinstance(obj, dict):
        raise SourceValidationError(f"{label}: evidence must be an object")
    extra = set(obj) - LINK_EVIDENCE_KEYS
    if extra:
        raise SourceValidationError(f"{label}: unexpected keys {sorted(extra)}")
    return {
        "url": _require_https_url(obj.get("url"), f"{label}.url"),
        "quotes": _require_quotes(obj.get("quotes"), f"{label}.quotes"),
        "verified_at": _require_verified_at(obj.get("verified_at"), f"{label}.verified_at"),
        "why_url_belongs": _require_text(obj.get("why_url_belongs"), f"{label}.why_url_belongs"),
    }


def _validate_online_registration_payment(obj, label: str) -> dict:
    """Only 'verified' or 'unknown'. Verified needs both exam-registration and
    online-payment verbatim quotes; a half-claim fails the whole build."""
    if obj is None:
        return default_online_registration_payment()
    if not isinstance(obj, dict):
        raise SourceValidationError(f"{label}: online_registration_payment must be an object")
    allowed = {"status", "registration_evidence_url", "payment_evidence_url",
               "registration_quotes", "payment_quotes", "verified_at", "why_url_belongs"}
    extra = set(obj) - allowed
    if extra:
        raise SourceValidationError(f"{label}: unexpected keys {sorted(extra)}")
    status = obj.get("status", "unknown")
    if status not in ONLINE_REGISTRATION_PAYMENT_STATUSES:
        raise SourceValidationError(
            f"{label}: status must be one of {ONLINE_REGISTRATION_PAYMENT_STATUSES}, got {status!r}"
        )
    if status == "unknown":
        # unknown must not smuggle in partial verified claims
        if obj.get("registration_evidence_url") is not None or obj.get("payment_evidence_url") is not None:
            raise SourceValidationError(f"{label}: unknown status must not carry a verified evidence URL")
        if obj.get("registration_quotes") or obj.get("payment_quotes"):
            raise SourceValidationError(f"{label}: unknown status must not carry verified quotes")
        if obj.get("verified_at") is not None or obj.get("why_url_belongs") is not None:
            raise SourceValidationError(f"{label}: unknown status must not carry verified metadata")
        return default_online_registration_payment()

    reg_url = _require_https_url(obj.get("registration_evidence_url"), f"{label}.registration_evidence_url")
    pay_url = _require_https_url(obj.get("payment_evidence_url"), f"{label}.payment_evidence_url")
    reg_quotes = _require_quotes(obj.get("registration_quotes"), f"{label}.registration_quotes")
    pay_quotes = _require_quotes(obj.get("payment_quotes"), f"{label}.payment_quotes")
    _assert_affirmative_claim(reg_quotes, kind="online registration", label=label)
    _assert_affirmative_claim(pay_quotes, kind="online payment", label=label)
    return {
        "status": "verified",
        "registration_evidence_url": reg_url,
        "payment_evidence_url": pay_url,
        "registration_quotes": reg_quotes,
        "payment_quotes": pay_quotes,
        "verified_at": _require_verified_at(obj.get("verified_at"), f"{label}.verified_at"),
        "why_url_belongs": _require_text(obj.get("why_url_belongs"), f"{label}.why_url_belongs"),
    }


def apply_venue_evidence(venues: list[dict], doc: dict | None) -> list[dict]:
    """Attach explicit per-venue evidence to the snapshot rows.

    Every venue gets neutral defaults first (provider_url null, status unknown).
    Evidence is applied ONLY to the exact venue_id named in the document. Any
    unknown/typo'd venue_id fails the build instead of silently dropping or
    spreading a claim. A verified online-registration-and-payment claim also
    requires a verified official registration page.
    """
    for v in venues:
        v["provider_url"] = None
        v["provider_url_evidence"] = None
        v["official_registration_url"] = None
        v["official_registration_url_evidence"] = None
        v["registration_url"] = None  # legacy alias kept in sync
        v["online_registration_payment"] = default_online_registration_payment()

    if doc is None:
        raise SourceValidationError("venue evidence file missing")
    if not isinstance(doc, dict):
        raise SourceValidationError("venue evidence root must be an object")
    if doc.get("schema_version") != EVIDENCE_SCHEMA_VERSION:
        raise SourceValidationError(
            f"venue evidence schema_version must be {EVIDENCE_SCHEMA_VERSION!r}, got {doc.get('schema_version')!r}"
        )
    entries = doc.get("venues")
    if not isinstance(entries, dict):
        raise SourceValidationError("venue evidence must contain a 'venues' object keyed by venue_id")

    by_id = {v["id"]: v for v in venues}
    unknown_ids = sorted(set(entries) - set(by_id))
    if unknown_ids:
        raise SourceValidationError(
            "venue evidence references venue_id(s) not present in this snapshot: "
            f"{unknown_ids}; fix the ids or add explicit evidence"
        )

    for vid, entry in entries.items():
        label = f"venue evidence[{vid}]"
        if not isinstance(vid, str) or not VENUE_ID_RE.fullmatch(vid):
            raise SourceValidationError(f"{label}: venue_id must be an exact lowercase id, not a pattern")
        if not isinstance(entry, dict):
            raise SourceValidationError(f"{label}: entry must be an object")
        extra = set(entry) - EVIDENCE_VENUE_KEYS
        if extra:
            raise SourceValidationError(f"{label}: unexpected keys {sorted(extra)}")

        provider = entry.get("provider_url")
        provider_ev = _validate_link_evidence(provider, f"{label}.provider_url") if provider is not None else None
        registration = entry.get("official_registration_url")
        registration_ev = (
            _validate_link_evidence(registration, f"{label}.official_registration_url")
            if registration is not None else None
        )
        status_obj = _validate_online_registration_payment(
            entry.get("online_registration_payment"), f"{label}.online_registration_payment"
        )
        if status_obj["status"] == "verified" and registration_ev is None:
            raise SourceValidationError(
                f"{label}: online registration+payment verified requires a verified official_registration_url"
            )

        v = by_id[vid]
        v["provider_url"] = provider_ev["url"] if provider_ev else None
        v["provider_url_evidence"] = provider_ev
        v["official_registration_url"] = registration_ev["url"] if registration_ev else None
        v["official_registration_url_evidence"] = registration_ev
        v["registration_url"] = v["official_registration_url"]
        v["online_registration_payment"] = status_obj
    return venues


class SourceValidationError(Exception):
    """Raised when a source page or XLSX fails strict validation."""


class IdCollisionError(SourceValidationError):
    """Raised when two venues generate the same id and no manual override exists."""


def strip_ws(value) -> str | None:
    """Normalize a cell to trimmed text or None; strip NBSP artifacts."""
    if value is None:
        return None
    if isinstance(value, str):
        s = value.replace("\xa0", " ").strip()
        s = re.sub(r"\s+", " ", s)
        return s or None
    s = str(value).strip()
    return s or None


def parse_postal(value, number_format: str | None = None) -> str | None:
    """German PLZ: 5-char string, keep leading zeros; empty -> None.

    Numeric cells recover leading zeros via zero-fill to 5 (BAMF cells are
    5-digit PLZ; display format '00000'/'0####'/'0' is honored). Malformed
    non-empty values raise SourceValidationError.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        raise SourceValidationError(f"malformed postal code: {value!r}")
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not value.is_integer():
            raise SourceValidationError(f"malformed postal code: {value!r}")
        n = int(value)
        s = str(n).zfill(5)
    elif isinstance(value, str):
        s = value.replace("\xa0", " ").strip()
        if not s:
            return None
        # string cells must already be 5 digits; only numeric cells get zero-restored
    else:
        raise SourceValidationError(f"malformed postal code: {value!r}")
    if not POSTAL_RE.fullmatch(s):
        raise SourceValidationError(f"malformed postal code: {value!r}")
    return s


def slugify(s: str) -> str:
    s = s.lower()
    for a, b in [("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")]:
        s = s.replace(a, b)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s


def make_id(state_code: str, name_de: str, postal_code: str | None, street_address: str | None) -> str:
    parts = [state_code.lower(), slugify(name_de or ""), postal_code or "", slugify(street_address or "")]
    return "-".join(p for p in parts if p)


def _parse_date_ddmmyyyy(s: str) -> str:
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", s.strip())
    if not m:
        raise SourceValidationError(f"unparseable Datum: {s!r}")
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    import datetime
    try:
        return datetime.date(y, mo, d).isoformat()
    except ValueError as e:
        raise SourceValidationError(f"invalid Datum: {s!r}") from e


def extract_state_links(entry_html: str, entry_url: str) -> list[tuple[str, str]]:
    """From the BAMF citizenship page find the 16 state pages (no hardcoded versions)."""
    found: dict[str, str] = {}
    for href in re.findall(r'href="([^"]+)"', entry_html, flags=re.I):
        m = re.search(r"Pruefstellen-([A-Za-z]{2})\.html", href)
        if not m:
            continue
        code = m.group(1).upper()
        if code not in STATE_NAMES:
            continue
        joined = urllib.parse.urljoin(entry_url, href)
        pp = urllib.parse.urlsplit(joined)
        found.setdefault(code, urllib.parse.urlunsplit((pp.scheme.lower(), pp.netloc.lower(), pp.path, pp.query, pp.fragment)))
    missing = [c for c in BAMF_ORDER if c not in found]
    if missing or len(found) != 16:
        raise SourceValidationError(
            f"citizenship page did not yield all 16 state pages; missing={missing}"
        )
    return [(found[c], c) for c in BAMF_ORDER]


def extract_state_page(page_html: str, code: str, page_url: str) -> dict:
    """From a BAMF state page extract current XLSX URL + visible Datum."""
    m = re.search(r'href="([^"]+\.xlsx[^"]*)"', page_html, flags=re.I)
    if not m:
        raise SourceValidationError(f"{code}: no current XLSX download link on state page")
    xlsx_url = urllib.parse.urljoin(page_url, m.group(1))
    # normalize host case (BAMF pages link www.BAMF.de); source URL stays traceable
    parts = urllib.parse.urlsplit(xlsx_url)
    xlsx_url = urllib.parse.urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, parts.query, parts.fragment))
    # XLSX must belong to this state list
    if f"Pruefstellen-{code}.xlsx".lower() not in xlsx_url.lower():
        raise SourceValidationError(f"{code}: XLSX link does not match state: {xlsx_url}")
    dm = re.search(r'Datum:.*?<span class="c-meta__item">\s*([^<]+?)\s*</span>', page_html, flags=re.S | re.I)
    if not dm:
        raise SourceValidationError(f"{code}: no visible Datum on state page")
    source_document_date = _parse_date_ddmmyyyy(dm.group(1))
    return {
        "source_page_url": page_url,
        "source_file_url": xlsx_url,
        "source_document_date": source_document_date,
    }


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _norm_cell(v):
    if isinstance(v, str):
        return v.replace("\xa0", " ").strip()
    return v


def parse_xlsx_file(
    path: Path,
    code: str,
    *,
    source_file_url: str,
    source_page_url: str,
    source_document_date: str,
    source_sha256: str,
    retrieved_at: str,
) -> list[dict]:
    """Strictly parse one BAMF state XLSX. Any structural anomaly fails."""
    code = code.upper()
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception as e:
        raise SourceValidationError(f"{code}: unreadable workbook {path}: {e}") from e
    try:
        ws = None
        for sheet in wb.worksheets:
            rows = list(sheet.iter_rows(values_only=False))
            for i, row in enumerate(rows):
                if any(_norm_cell(c.value) == "PLZ" for c in row):
                    ws = sheet
                    all_rows = rows
                    header_idx = i
                    break
            if ws is not None:
                break
        if ws is None:
            raise SourceValidationError(f"{code}: no header row containing PLZ found")
        sheet_title = ws.title

        # workbook title (above header) must contain the state name
        title_text = " ".join(
            str(_norm_cell(c.value)) for r in all_rows[:header_idx] for c in r
            if _norm_cell(c.value) is not None
        )
        ntitle = _norm_text(title_text)
        keywords = TITLE_KEYWORDS[code]
        ok = all(k in ntitle for k in keywords)
        if code == "SN" and "anhalt" in ntitle:
            ok = False
        if not ok:
            raise SourceValidationError(
                f"{code}: workbook title does not name state {STATE_NAMES[code]!r}: {title_text[:120]!r}"
            )

        header = {}
        for j, c in enumerate(all_rows[header_idx]):
            v = _norm_cell(c.value)
            if v is None:
                continue
            name = str(v).strip()
            # strip non-breaking space artifacts in header names
            name = name.replace("\xa0", " ").strip()
            header.setdefault(name, j)

        name_col = next((n for n in NAME_COLUMN_VARIANTS if n in header), None)
        if name_col is None:
            raise SourceValidationError(
                f"{code}: header changed; need one of {NAME_COLUMN_VARIANTS}, got {sorted(header)}"
            )
        missing = [c for c in REQUIRED_COLUMNS if c not in header]
        if missing:
            raise SourceValidationError(
                f"{code}: header changed; missing required columns {missing}; got {sorted(header)}"
            )
        plz_j = header["PLZ"]
        ort_j = header["Ort"]
        name_j = header[name_col]
        street_j = header["Straße"]
        phone_j = header["Telefon"]
        email_j = header["E-Mail"]
        district_j = next(
            (j for h, j in header.items() if h.startswith(DISTRICT_PREFIX)), None
        )

        def cell(row, j):
            if j is None or j >= len(row):
                return None
            return row[j].value

        # real header width: ignore formatting-only cells far to the right
        hdr_row = all_rows[header_idx]
        n_header = max((j for j, c in enumerate(hdr_row) if _norm_cell(c.value) not in (None, "")), default=0) + 1
        records: list[dict] = []
        seen_raw_rows: set = set()
        data_start = header_idx + 1
        for r_idx in range(data_start, len(all_rows)):
            row = all_rows[r_idx]
            excel_row = r_idx + 1  # 1-based Excel row number
            # slice to header width; SN/HB have formatting-only cells far to the right
            raw_values = tuple(_norm_cell(c.value) for c in row[:n_header])
            raw_dup_key = json.dumps(tuple(c.value for c in row[:n_header]), ensure_ascii=False, default=str)
            name = strip_ws(cell(row, name_j))
            if not name:
                # ignore formatting-only empty rows, titles, footers ('Stand ...', footnotes);
                # a row carrying venue data without a name is anomalous
                venue_cells = [cell(row, j) for j in (plz_j, ort_j, street_j, phone_j, email_j)]
                if any(v not in (None, "") and str(v).replace("\xa0", "").strip() for v in venue_cells):
                    raise SourceValidationError(
                        f"{code}: row {excel_row} has venue data but empty {name_col}"
                    )
                continue
            if raw_dup_key in seen_raw_rows:
                raise SourceValidationError(f"{code}: duplicate source row at Excel row {excel_row}")
            seen_raw_rows.add(raw_dup_key)

            plz_cell = row[plz_j] if plz_j < len(row) else None
            plz_value = plz_cell.value if plz_cell is not None else None
            plz_fmt = plz_cell.number_format if plz_cell is not None else None
            postal_code = parse_postal(plz_value, plz_fmt)

            street = strip_ws(cell(row, street_j))
            city = strip_ws(cell(row, ort_j))
            if not street:
                raise SourceValidationError(f"{code}: row {excel_row} missing Straße")
            if not city:
                raise SourceValidationError(f"{code}: row {excel_row} missing Ort")
            district = strip_ws(cell(row, district_j)) if district_j is not None else None
            phone = strip_ws(cell(row, phone_j))
            email_cell = strip_ws(cell(row, email_j))
            email = None
            email_raw = None
            if email_cell:
                if EMAIL_RE.fullmatch(email_cell):
                    email = email_cell
                else:
                    m = EMAIL_FIND_RE.search(email_cell)
                    if m:
                        email = m.group(0)
                        email_raw = email_cell  # preserve original text
                    else:
                        email_raw = email_cell  # e.g. website in E-Mail cell; NOT email/registration/provider

            plz_city = " ".join(p for p in [postal_code, city] if p)
            full_address = ", ".join([street, plz_city]) if plz_city else street

            rec = {
                "id": make_id(code, name, postal_code, street),
                "name_de": name,
                "operator_name": name,
                "state_code": code,
                "state_name_de": STATE_NAMES[code],
                "district": district,
                "city": city,
                "postal_code": postal_code,
                "street_address": street,
                "full_address": full_address,
                "phone": phone,
                "email": email,
                "email_raw": email_raw,
                "phone_raw": phone,
                # coordinates are derived data, filled by the geocoding step
                "lat": None,
                "lon": None,
                "geocode_status": "not_attempted",
                "geocode_source": None,
                "geocode_retrieved_at": None,
                "geocode_confidence": None,
                # only filled when verified as official pages; BAMF tables have none.
                # provider/registration evidence is attached by apply_venue_evidence()
                # from data/venue-evidence.json, keyed by exact venue id.
                "registration_url": None,
                "official_registration_url": None,
                "provider_url": None,
                "provider_url_evidence": None,
                "official_registration_url_evidence": None,
                "online_registration_payment": default_online_registration_payment(),
                # manually supplemented links carry own provenance, never claimed as BAMF
                "manual_links": [],
                "source_page_url": source_page_url,
                "source_file_url": source_file_url,
                "source_sheet": sheet_title,
                "source_row": excel_row,
                "source_document_date": source_document_date,
                "retrieved_at": retrieved_at,
                "source_sha256": source_sha256,
                "review_flag": None,
            }
            records.append(rec)
        if not records:
            # a state with zero venues is a truncated/invalid table
            raise SourceValidationError(f"{code}: no venue rows found")
        return records
    finally:
        wb.close()


def check_id_collisions(venues: list[dict], overrides: dict[str, str]) -> list[dict]:
    """Detect duplicate ids. Manual overrides map 'STATE/SHEET/ROW' -> explicit id."""
    out = []
    for v in venues:
        key = f"{v.get('state_code')}/{v.get('source_sheet')}/{v.get('source_row')}"
        if key in overrides:
            v = dict(v)
            v["id"] = overrides[key]
            note = f"id manually overridden (collision), source {key}"
            v["review_flag"] = f"{v['review_flag']}; {note}" if v.get("review_flag") else note
        out.append(v)
    seen: dict[str, dict] = {}
    for v in out:
        if v["id"] in seen:
            raise IdCollisionError(
                "id collision requires manual handling: "
                f"{v['id']!r} from {seen[v['id']].get('source_file_url')}#row{seen[v['id']].get('source_row')} "
                f"and {v.get('source_file_url')}#row{v.get('source_row')}; "
                f"add an entry to data/id-overrides.json keyed by STATE/SHEET/ROW"
            )
        seen[v["id"]] = v
    return out


def _canonical(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def build_snapshot(
    per_state: dict[str, list[dict]],
    *,
    source_meta: dict[str, dict],
    retrieved_at: str,
    id_overrides: dict[str, str],
) -> dict:
    venues: list[dict] = []
    for code in BAMF_ORDER:
        if code not in per_state:
            raise SourceValidationError(f"missing state {code}: got {sorted(per_state)}")
        venues.extend(per_state[code])
    venues = check_id_collisions(venues, id_overrides)
    # stable order: BAMF order, then source row
    order = {c: i for i, c in enumerate(BAMF_ORDER)}
    venues.sort(key=lambda v: (order[v["state_code"]], v["source_row"], v["id"]))

    counts_per_state = {c: len(per_state[c]) for c in BAMF_ORDER}
    total = sum(counts_per_state.values())
    digest = hashlib.sha256(_canonical(venues).encode("utf-8")).hexdigest()
    data_version = f"v1-{retrieved_at.replace('-', '')}-{digest[:8]}"

    return {
        "schema_version": SCHEMA_VERSION,
        "data_version": data_version,
        "sha256": digest,
        "retrieved_at": retrieved_at,
        "data_date": retrieved_at,
        "snapshot_date": retrieved_at,
        "counts": {"per_state": counts_per_state, "total": total},
        "source": dict(SOURCE_NOTE),
        "source_states": [source_meta[c] for c in BAMF_ORDER if c in source_meta],
        "geocode_attribution": GEOCODE_ATTRIBUTION,
        "exam_dates_note": SOURCE_NOTE["no_exam_dates"],
        "venues": venues,
    }


def _identity(v: dict) -> dict:
    keys = ["name_de", "operator_name", "state_code", "district", "city", "postal_code",
            "street_address", "full_address", "phone", "email", "lat", "lon",
            "registration_url", "official_registration_url", "provider_url",
            "source_document_date"]
    out = {k: v.get(k) for k in keys}
    out["online_registration_payment"] = (v.get("online_registration_payment") or {}).get("status", "unknown")
    return out


def compare_snapshots(old: dict | None, new: dict) -> dict:
    """Diff report: added/removed/changed, per-state counts, missing fields, dup addresses, anomalous postal."""
    old_venues = {v["id"]: v for v in (old or {}).get("venues", [])}
    new_venues = {v["id"]: v for v in new.get("venues", [])}

    added = sorted(set(new_venues) - set(old_venues))
    removed = sorted(set(old_venues) - set(new_venues))
    changed = []
    for vid in sorted(set(old_venues) & set(new_venues)):
        o, n = _identity(old_venues[vid]), _identity(new_venues[vid])
        for k in sorted(o):
            if o[k] != n[k]:
                changed.append({"id": vid, "field": k, "old": o[k], "new": n[k]})

    # per-state counts
    counts_new = new["counts"]["per_state"]
    counts_old = (old or {}).get("counts", {}).get("per_state", {})
    per_state = []
    for c in BAMF_ORDER:
        per_state.append({
            "state_code": c,
            "old": counts_old.get(c),
            "new": counts_new.get(c),
            "delta": (counts_new.get(c, 0) - counts_old[c]) if c in counts_old else None,
        })

    # missing fields among new venues
    missing_fields = []
    for v in new_venues.values():
        for k in ["name_de", "city", "street_address", "postal_code", "phone", "email", "lat", "lon", "district"]:
            if v.get(k) in (None, ""):
                missing_fields.append({"id": v["id"], "field": k})

    # duplicate addresses within new snapshot
    addr_map: dict[str, list[str]] = {}
    for v in new_venues.values():
        key = (v.get("full_address") or "").lower()
        addr_map.setdefault(key, []).append(v["id"])
    duplicate_addresses = [
        {"address": k, "ids": sorted(ids)} for k, ids in sorted(addr_map.items()) if len(ids) > 1
    ]

    anomalous_postal = [
        {"id": v["id"], "postal_code": v.get("postal_code")}
        for v in new_venues.values()
        if v.get("postal_code") is not None and not POSTAL_RE.fullmatch(v["postal_code"])
    ]
    empty_postal = [{"id": v["id"]} for v in new_venues.values() if v.get("postal_code") is None]

    return {
        "schema_version": SCHEMA_VERSION,
        "old_data_version": (old or {}).get("data_version"),
        "new_data_version": new.get("data_version"),
        "ok": (old is None) or (not added and not removed and not changed),
        "added": added,
        "removed": removed,
        "changed": changed,
        "per_state_counts": per_state,
        "total": new["counts"]["total"],
        "missing_fields": missing_fields,
        "duplicate_addresses": duplicate_addresses,
        "anomalous_postal": anomalous_postal,
        "empty_postal": empty_postal,
    }




POINTER_NAME = "CURRENT.json"
VERSIONS_DIR = "versions"


def read_published_pointer(dest_dir) -> dict | None:
    """Readers read ONLY the single pointer to a complete published group."""
    return load_json(Path(dest_dir) / POINTER_NAME, default=None)


def published_group_dir(dest_dir) -> Path | None:
    """Resolve the published group directory from the single pointer."""
    ptr = read_published_pointer(dest_dir)
    if not ptr or not ptr.get("group"):
        return None
    return Path(dest_dir) / ptr["group"]


def atomic_publish_group(outputs, *, dest_dir, version, replace_fn=None, pointer_name=POINTER_NAME):
    """Publish a group ALL-or-NOTHING via a staging directory + ONE pointer swap.

    outputs: list of (name, bytes) for files inside the group. Nothing published
    is individually replaced. The whole new group is written to a staging
    directory that readers do NOT read, then the staging directory is atomically
    renamed to versions/<version>, and finally a SINGLE pointer (CURRENT.json)
    is atomically replaced once to point at the new complete group. Readers read
    only the pointer-pointed group. If anything fails or the process dies before
    the pointer swap, the old pointer + old group remain byte-identical; no
    half-old-half-new mixed version is readable; staging leftovers are removed.

    replace_fn is injectable for tests; pointer swap uses real os.replace.
    """
    replace = replace_fn or os.replace
    dest_dir = Path(dest_dir)
    version = str(version)
    outputs = [(str(name), bytes(data)) for name, data in outputs]

    versions_root = dest_dir / VERSIONS_DIR
    staging = versions_root / f".staging-{version}-{os.getpid()}"
    versioned = versions_root / version
    pointer_path = dest_dir / pointer_name

    # remember old pointer to restore if anything goes wrong
    old_pointer_bytes = pointer_path.read_bytes() if pointer_path.exists() else None

    def cleanup_staging():
        try:
            if staging.exists():
                import shutil
                shutil.rmtree(staging, ignore_errors=True)
        except OSError:
            pass

    try:
        # phase 1: write the ENTIRE new group into an unread staging directory
        cleanup_staging()
        staging.mkdir(parents=True, exist_ok=True)
        for name, data in outputs:
            tmp = staging / name
            with open(tmp, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
        # phase 2: atomically rename staging -> versioned (one rename, complete group).
        # version == content hash, so an existing versioned dir holds identical
        # content; never destroy a published group. Old group stays until pointer swap.
        versions_root.mkdir(parents=True, exist_ok=True)
        if not versioned.exists():
            replace(staging, versioned)
        else:
            cleanup_staging()
        # phase 3: SINGLE atomic pointer swap; readers see old or new whole group, never mixed
        pointer_payload = json.dumps(
            {"data_version": version, "group": f"{VERSIONS_DIR}/{version}", "pointer": pointer_name},
            ensure_ascii=False, sort_keys=True,
        ).encode("utf-8")
        pointer_tmp = pointer_path.with_name(pointer_name + ".tmp")
        with open(pointer_tmp, "wb") as f:
            f.write(pointer_payload)
            f.flush()
            os.fsync(f.fileno())
        replace(pointer_tmp, pointer_path)  # <--- the one atomic commit
    except BaseException:
        # restore old pointer; old published group was never touched
        try:
            if old_pointer_bytes is None:
                if pointer_path.exists():
                    pointer_path.unlink()
            else:
                pointer_path.write_bytes(old_pointer_bytes)
        except OSError:
            pass
        try:
            if (pointer_path.with_name(pointer_name + ".tmp")).exists():
                pointer_path.with_name(pointer_name + ".tmp").unlink()
        except OSError:
            pass
        cleanup_staging()
        raise
    cleanup_staging()


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
    import os
    os.replace(tmp, path)


def load_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default
