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
                # only filled when verified as official pages; BAMF tables have none
                "registration_url": None,
                "provider_url": None,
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
            "registration_url", "provider_url", "source_document_date"]
    return {k: v.get(k) for k in keys}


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
