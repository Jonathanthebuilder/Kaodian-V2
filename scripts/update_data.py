#!/usr/bin/env python3
"""Build a versioned BAMF venues snapshot (slice 1: data).

Online (default):
  python3 scripts/update_data.py
Offline (no network; pre-downloaded batch):
  python3 scripts/update_data.py --offline-dir data/raw/bamf-2026-11-28 --no-geocode

Outputs (atomic; on ANY failure exit non-zero and leave existing files untouched):
  <output-dir>/venues.v1.json     versioned snapshot (schema v1, 662 BAMF rows)
  <output-dir>/manifest.json      data_version + sha256 + sources + counts
  <output-dir>/diff-report.json   added/removed/changed vs previous snapshot
  <output-dir>/geocode-manual-queue.json  venues needing human geocode review
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
import http.client
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import bamf_snapshot as bs  # noqa: E402

REPO_ROOT = SCRIPT_DIR.parent

# injectable for tests; atomic group rename uses real os.replace for rollback
REPLACE = os.replace
USER_AGENT = "kaodian-upgrade/1.0 (+https://github.com/Jonathanthebuilder/Kaodian-V2; contact zhao.jonathan@gmail.com)"
DEFAULT_ID_OVERRIDES = REPO_ROOT / "data" / "id-overrides.json"
DEFAULT_GEOCODE_CACHE = REPO_ROOT / "data" / "geocode" / "nominatim-cache.json"
DEFAULT_GEOCODE_OVERRIDES = REPO_ROOT / "data" / "geocode" / "overrides.json"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
REVIEW_NOTE_SN = (
    "geographic anomaly in official source (name says Bitterfeld/Wolfen; "
    "listed in SN file with district Landkreis Anhalt-Bitterfeld); kept in "
    "official state, flagged for manual review, NOT moved"
)


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def http_get(url: str, timeout: int = 60, tries: int = 4) -> bytes:
    last: Exception | None = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status != 200:
                    raise bs.SourceValidationError(f"HTTP {resp.status} for {url}")
                data = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            return data
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException, OSError, bs.SourceValidationError) as e:
            last = e
            time.sleep(1.5 * (attempt + 1))
    raise bs.SourceValidationError(f"download failed after {tries} tries: {url}: {last}")


def sha256_bytes(data: bytes) -> str:
    import hashlib
    return hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------
# geocoding (derived data; original BAMF address untouched)
# --------------------------------------------------------------------------

def _geo_key(text: str) -> str:
    s = text.replace("\xa0", " ").lower()
    s = re.sub(r"[^a-z0-9äöüß]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def geocode_address(address: str, cache: dict, *, network: bool, retrieved_at: str) -> dict | None:
    """Resolve via Nominatim (1 req/sec, Germany, attribution); cache in repo.

    Returns {'lat','lon','confidence','source','raw_match'} or None. Cached
    misses are remembered. Never raises for a single venue.
    """
    key = _geo_key(address)
    if not key:
        return None
    if key in cache:
        return cache[key]
    if not network:
        return None
    url = NOMINATIM_URL + "?" + urllib.parse.urlencode({
        "format": "jsonv2", "addressdetails": "1", "limit": "1",
        "countrycodes": "de", "q": address,
    })
    result = None
    try:
        time.sleep(1.05)  # Nominatim: max 1 request per second
        data = json.loads(http_get(url, timeout=30, tries=2).decode("utf-8", "replace"))
        if isinstance(data, list) and data:
            hit = data[0]
            lat = float(hit["lat"]); lon = float(hit["lon"])
            rank = hit.get("place_rank")
            conf = round(min(1.0, (rank or 0) / 30.0), 3) if rank is not None else 0.5
            result = {
                "lat": lat, "lon": lon, "confidence": conf,
                "source": "OpenStreetMap Nominatim",
                "license": "ODbL-1.0; data © OpenStreetMap contributors",
                "retrieved_at": retrieved_at,
                "query": address,
                "raw_match": {
                    "display_name": hit.get("display_name"),
                    "osm_type": hit.get("osm_type"),
                    "osm_id": hit.get("osm_id"),
                    "place_rank": rank,
                    "category": hit.get("category"),
                    "type": hit.get("type"),
                },
            }
    except (bs.SourceValidationError, ValueError, KeyError, TypeError):
        result = None
    cache[key] = result
    return result


def _save_cache(cache_path: Path, cache: dict) -> None:
    cache = {k: v for k, v in cache.items() if not k.startswith("__")}
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, cache_path)


def apply_geocoding(venues: list[dict], *, cache_path: Path, overrides_path: Path,
                    network: bool, retrieved_at: str, min_confidence: float = 0.4) -> tuple[list[dict], list[dict]]:
    cache = bs.load_json(cache_path, default={}) or {}
    overrides = bs.load_json(overrides_path, default={}) or {}
    manual_queue: list[dict] = []
    for v in venues:
        ov = overrides.get(v["id"])
        if ov:
            # manually corrected DERIVED coordinates; original address untouched
            v["lat"] = ov.get("lat"); v["lon"] = ov.get("lon")
            v["geocode_status"] = "manual"
            v["geocode_source"] = ov.get("source", "manual override")
            v["geocode_retrieved_at"] = ov.get("verified_at")
            v["geocode_confidence"] = 1.0
            if ov.get("manual_links"):
                v["manual_links"].extend(ov["manual_links"])
            continue
        query = v["full_address"]
        before = len(cache)
        hit = geocode_address(query, cache, network=network, retrieved_at=retrieved_at)
        if len(cache) != before and len(cache) % 10 == 0:
            _save_cache(cache_path, cache)
        if hit and hit.get("confidence", 0) >= min_confidence:
            v["lat"] = hit["lat"]; v["lon"] = hit["lon"]
            v["geocode_status"] = "ok"
            v["geocode_source"] = hit.get("source", "OpenStreetMap Nominatim")
            v["geocode_retrieved_at"] = hit.get("retrieved_at")
            v["geocode_confidence"] = hit.get("confidence")
        else:
            v["lat"] = None; v["lon"] = None
            v["geocode_status"] = "failed" if hit is None else "low_confidence"
            v["geocode_source"] = None
            v["geocode_retrieved_at"] = None
            v["geocode_confidence"] = hit.get("confidence") if hit else None
            manual_queue.append({
                "id": v["id"], "full_address": v["full_address"],
                "state_code": v["state_code"], "reason": v["geocode_status"],
            })
    _save_cache(cache_path, cache)
    return venues, manual_queue


def build_postal_and_city_caches(venues: list[dict], out_dir: Path) -> None:
    """Derived lookup caches for user queries (postal/city -> centroid)."""
    postal: dict[str, list] = {}
    city: dict[str, list] = {}
    for v in venues:
        if v.get("lat") is None or v.get("lon") is None:
            continue
        if v.get("postal_code"):
            postal.setdefault(v["postal_code"], []).append((v["lat"], v["lon"]))
        ckey = bs.slugify(v["city"])
        city.setdefault(ckey, {"name": v["city"], "state_code": v["state_code"], "points": []})
        city[ckey]["points"].append((v["lat"], v["lon"]))
        # also index 'name zh-insensitive' raw lower
        city.setdefault(v["city"].lower(), city[ckey])
    def centroid(points):
        n = len(points)
        return {"lat": round(sum(p[0] for p in points) / n, 6),
                "lon": round(sum(p[1] for p in points) / n, 6), "n": n}
    postal_out = {k: centroid(pts) for k, pts in sorted(postal.items())}
    city_out = {}
    for k, v in sorted(city.items()):
        pts = v["points"]
        city_out[k] = {"name": v["name"], "state_code": v["state_code"], **centroid(pts)}
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, obj in [("postal-centroids.json", postal_out), ("city-centroids.json", city_out)]:
        p = out_dir / name
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, p)


# --------------------------------------------------------------------------
# main build
# --------------------------------------------------------------------------

def fetch_source_document_date_offline(batch_dir: Path, code: str, sources_meta: dict) -> str:
    meta = sources_meta.get(code, {})
    if meta.get("source_document_date"):
        return meta["source_document_date"]
    return "1970-01-01"  # synthetic offline fixture without Datum


def build(args) -> None:
    retrieved_at = args.retrieved_at or datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # published group is versioned + read via a single pointer (CURRENT.json);
    # readers read only the pointer-pointed complete group.
    published_dir = bs.published_group_dir(output_dir)
    snap_path = (published_dir / "venues.v1.json") if published_dir else (output_dir / "venues.v1.json")
    previous = bs.load_json(snap_path, default=None)

    id_overrides = bs.load_json(Path(args.id_overrides), default={}) or {}

    per_state: dict[str, list[dict]] = {}
    source_meta: dict[str, dict] = {}
    tmpdir_obj = None
    _deferred_raw = None
    try:
        if args.offline_dir:
            batch_dir = Path(args.offline_dir)
            sources_meta = bs.load_json(batch_dir / "sources.json", default={}) or {}
            for code in bs.BAMF_ORDER:
                xlsx = batch_dir / f"{code}.xlsx"
                if not xlsx.exists():
                    raise bs.SourceValidationError(f"missing downloaded XLSX for state {code}: {xlsx}")
                meta = sources_meta.get(code, {})
                sha = bs.sha256_file(xlsx)
                if meta.get("source_sha256") and meta["source_sha256"] != sha:
                    raise bs.SourceValidationError(f"{code}: SHA-256 mismatch vs sources.json")
                page_url = meta.get("source_page_url") or bs.STATE_PAGE_TEMPLATE.format(code=code)
                file_url = meta.get("source_file_url") or bs.XLSX_CANONICAL_TEMPLATE.format(code=code)
                doc_date = fetch_source_document_date_offline(batch_dir, code, sources_meta)
                records = bs.parse_xlsx_file(
                    xlsx, code, source_file_url=file_url, source_page_url=page_url,
                    source_document_date=doc_date, source_sha256=sha, retrieved_at=retrieved_at,
                )
                per_state[code] = records
                source_meta[code] = {
                    "state_code": code, "state_name_de": bs.STATE_NAMES[code],
                    "source_page_url": page_url, "source_file_url": file_url,
                    "source_document_date": doc_date, "source_sha256": sha,
                    "row_count": len(records),
                    "source_sheet": records[0]["source_sheet"],
                }
        else:
            entry_html = http_get(bs.ENTRY_PAGE_URL).decode("utf-8", "replace")
            state_links = bs.extract_state_links(entry_html, bs.ENTRY_PAGE_URL)
            raw_root = Path(args.raw_dir) if args.raw_dir else (REPO_ROOT / "data" / "raw" / f"bamf-{retrieved_at}")
            raw_root.mkdir(parents=True, exist_ok=True)
            tmpdir_obj = tempfile.TemporaryDirectory(prefix="kaodian-bamf-")
            tmpdir = Path(tmpdir_obj.name)
            _raw_pending: dict[str, bytes] = {}
            collected_sources = {}
            for page_url, code in state_links:
                page_html = http_get(page_url).decode("utf-8", "replace")
                info = bs.extract_state_page(page_html, code, page_url)
                xlsx_bytes = http_get(info["source_file_url"])
                # XLSX type check: real zip container
                if not xlsx_bytes.startswith(b"PK\x03\x04"):
                    raise bs.SourceValidationError(f"{code}: downloaded file is not XLSX: {info['source_file_url']}")
                sha = sha256_bytes(xlsx_bytes)
                tmp_xlsx = tmpdir / f"{code}.xlsx"
                tmp_xlsx.write_bytes(xlsx_bytes)
                _raw_pending[code] = xlsx_bytes
                records = bs.parse_xlsx_file(
                    tmp_xlsx, code, source_file_url=info["source_file_url"],
                    source_page_url=page_url, source_document_date=info["source_document_date"],
                    source_sha256=sha, retrieved_at=retrieved_at,
                )
                per_state[code] = records
                source_meta[code] = {
                    "state_code": code, "state_name_de": bs.STATE_NAMES[code],
                    **info, "source_sha256": sha, "row_count": len(records),
                    "source_sheet": records[0]["source_sheet"],
                }
                collected_sources[code] = {
                    "source_page_url": page_url, "source_file_url": info["source_file_url"],
                    "source_document_date": info["source_document_date"], "source_sha256": sha,
                }
            _deferred_raw = (raw_root, _raw_pending, collected_sources)

        # ---- SN geographic anomaly flag (keep in official state; manual review)
        for v in per_state.get("SN", []):
            nm = v["name_de"]; ds = v.get("district") or ""
            if "Bitterfeld" in nm or "Wolfen" in nm or "Anhalt" in ds:
                v["review_flag"] = REVIEW_NOTE_SN

        # ---- counts gate: baseline + minimum states + no fewer than previous
        if args.baseline_counts is not None:
            b = args.baseline_counts
            if b.strip().startswith("{"):
                baseline = json.loads(b)
            elif Path(b).exists():
                baseline = json.loads(Path(b).read_text(encoding="utf-8"))
            else:
                raise bs.SourceValidationError(f"baseline counts not found: {b}")
        else:
            baseline = bs.BASELINE_COUNTS_2026_11_28
        actual = {c: len(per_state.get(c, [])) for c in bs.BAMF_ORDER}
        count_anomaly = {c: {"expected": baseline.get(c), "actual": actual[c]}
                         for c in bs.BAMF_ORDER if baseline.get(c) != actual[c]}
        if count_anomaly and not args.approve_counts:
            raise bs.SourceValidationError(
                "venue counts differ from approved baseline; manual review/approval required "
                f"(--approve-counts): {json.dumps(count_anomaly, ensure_ascii=False)}"
            )

        # ---- source-date regression check vs previously published snapshot
        if previous and not args.approve_counts:
            prev_dates = {s["state_code"]: s.get("source_document_date")
                          for s in previous.get("source_states", [])}
            regressions = {c: {"previous": prev_dates[c], "new": source_meta[c]["source_document_date"]}
                           for c in bs.BAMF_ORDER
                           if prev_dates.get(c) and source_meta[c]["source_document_date"] < prev_dates[c]}
            if regressions:
                raise bs.SourceValidationError(
                    f"source document date regression; manual approval required (--approve-counts): "
                    f"{json.dumps(regressions, ensure_ascii=False)}"
                )

        # ---- geocoding (derived; failures do NOT fail the build, no fabricated coords)
        manual_queue: list[dict] = []
        venues_flat = [v for c in bs.BAMF_ORDER for v in per_state[c]]
        if not args.no_geocode:
            venues_flat, manual_queue = apply_geocoding(
                venues_flat,
                cache_path=Path(args.geocode_cache),
                overrides_path=Path(args.geocode_overrides),
                network=not args.offline_dir and not args.geocode_no_network,
                retrieved_at=retrieved_at,
            )

        # ---- explicit hand-verified evidence keyed by exact venue_id.
        # Missing file, unknown venue_id, or a verified online-registration+
        # payment claim without BOTH verbatim quotes fails here, BEFORE any
        # publish; the existing published group is left byte-identical.
        evidence_path = Path(args.venue_evidence)
        evidence_doc = bs.load_json(evidence_path, default=None)
        if evidence_doc is None:
            raise bs.SourceValidationError(f"venue evidence file missing or unreadable: {evidence_path}")
        bs.apply_venue_evidence(venues_flat, evidence_doc)
        per_state = {c: [v for v in venues_flat if v["state_code"] == c] for c in bs.BAMF_ORDER}

        verified_online = [
            v["id"] for v in venues_flat
            if (v.get("online_registration_payment") or {}).get("status") == "verified"
        ]
        log(f"venue evidence: {len(evidence_doc.get('venues', {}))} explicit venue_id(s); "
            f"online registration+payment verified: {len(verified_online)} {verified_online}")

        snapshot = bs.build_snapshot(per_state, source_meta=source_meta,
                                     retrieved_at=retrieved_at, id_overrides=id_overrides)
        diff = bs.compare_snapshots(previous, snapshot)

        manifest = {
            "schema_version": bs.SCHEMA_VERSION,
            "data_version": snapshot["data_version"],
            "snapshot_file": "venues.v1.json",
            "sha256": snapshot["sha256"],
            "retrieved_at": snapshot["retrieved_at"],
            "data_date": snapshot["data_date"],
            "counts": snapshot["counts"],
            "sources": snapshot["source_states"],
            "source": snapshot["source"],
            "geocode_attribution": snapshot["geocode_attribution"],
            "exam_dates_note": snapshot["exam_dates_note"],
            "venue_evidence": {
                "source_file": "data/venue-evidence.json",
                "schema_version": bs.EVIDENCE_SCHEMA_VERSION,
                "explicit_venue_ids": sorted(evidence_doc.get("venues", {})),
                "online_registration_payment_verified": sorted(verified_online),
                "verified_at": evidence_doc.get("verified_at"),
                "rule": "Unknown is NOT unsupported. A verified online registration+payment claim requires verbatim exam-registration AND online-payment quotes; otherwise the build fails.",
            },
        }

        # ---- everything validated; publish outputs ALL-or-NOTHING:
        #      staging dir + single atomic pointer swap (readers read only CURRENT.json)
        payload_snap = (json.dumps(snapshot, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")
        payload_manifest = (json.dumps(manifest, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")
        payload_diff = (json.dumps(diff, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")
        payload_queue = (json.dumps(manual_queue, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")

        outputs: list[tuple[str, bytes]] = [
            ("venues.v1.json", payload_snap),
            ("manifest.json", payload_manifest),
            ("diff-report.json", payload_diff),
            ("geocode-manual-queue.json", payload_queue),
        ]
        bs.atomic_publish_group(outputs, dest_dir=output_dir, version=snapshot["data_version"], replace_fn=REPLACE)
        # raw official XLSX (traceability) written only after the snapshot group is published
        if _deferred_raw is not None:
            raw_root, pending, srcs = _deferred_raw
            raw_root.mkdir(parents=True, exist_ok=True)
            for code, blob in pending.items():
                bs.atomic_write_bytes(raw_root / f"{code}.xlsx", blob)
            bs.atomic_write_bytes(raw_root / "sources.json",
                                  json.dumps(srcs, ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8") + b"\n")
        if not args.no_geocode:
            build_postal_and_city_caches(snapshot["venues"], REPO_ROOT / "data" / "geocode")
            build_postal_and_city_caches(snapshot["venues"], output_dir / "geocode")

        log(f"OK data_version={snapshot['data_version']} total={snapshot['counts']['total']}")
        log(f"per_state={json.dumps(snapshot['counts']['per_state'])}")
        log(f"wrote versioned group under {output_dir}/versions/{snapshot['data_version']} + {output_dir}/{bs.POINTER_NAME}")
        if manual_queue:
            log(f"geocode manual queue: {len(manual_queue)} (see {output_dir}/{bs.VERSIONS_DIR}/{snapshot['data_version']}/geocode-manual-queue.json)")
    finally:
        if tmpdir_obj is not None:
            tmpdir_obj.cleanup()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--output-dir", default=str(REPO_ROOT / "public" / "data"))
    ap.add_argument("--offline-dir", default=None, help="directory with <CODE>.xlsx + optional sources.json; no network")
    ap.add_argument("--retrieved-at", default=None, help="batch retrieval date YYYY-MM-DD (default: today UTC)")
    ap.add_argument("--raw-dir", default=None, help="where to keep raw official XLSX (online mode)")
    ap.add_argument("--no-geocode", action="store_true")
    ap.add_argument("--geocode-no-network", action="store_true", help="geocode from repo cache only")
    ap.add_argument("--geocode-cache", default=str(DEFAULT_GEOCODE_CACHE))
    ap.add_argument("--geocode-overrides", default=str(DEFAULT_GEOCODE_OVERRIDES))
    ap.add_argument("--id-overrides", default=str(DEFAULT_ID_OVERRIDES))
    ap.add_argument("--venue-evidence", default=str(REPO_ROOT / "data" / "venue-evidence.json"),
                    help="hand-verified per-venue evidence keyed by exact venue_id")
    ap.add_argument("--baseline-counts", default=None, help="JSON string or path; default: verified 2026-11-28 table")
    ap.add_argument("--approve-counts", action="store_true", help="human approval for count/date changes")
    args = ap.parse_args(argv)
    if args.retrieved_at:
        try:
            datetime.date.fromisoformat(args.retrieved_at)
        except ValueError:
            print(f"--retrieved-at must be YYYY-MM-DD: {args.retrieved_at}", file=sys.stderr)
            return 2
    try:
        build(args)
        return 0
    except bs.SourceValidationError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        print("existing snapshot (if any) left untouched; retrieved_at/data_date NOT updated", file=sys.stderr)
        return 1
    except Exception as e:  # noqa: BLE001 - any failure must be non-zero + no writes
        print(f"ERROR: unexpected failure: {e!r}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
