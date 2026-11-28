// Geocoding adapters. No paid accounts, no keys in repo.
// RepoGeocoder: shipped caches + snapshot postal codes (offline-safe).
// NominatimGeocoder: OpenStreetMap Nominatim, max 1 req/sec, Germany scope,
// attribution, in-memory cache; production needs review of OSM usage policy
// and/or a self-hosted instance. NOT used by the offline test suite.
import { readFileSync, existsSync } from "node:fs";
import { join } from "node:path";

const NOMINATIM_URL = "https://nominatim.openstreetmap.org/search";
const USER_AGENT = "kaodian-upgrade/1.0 (+https://github.com/Jonathanthebuilder/Kaodian-V2; contact zhao.jonathan@gmail.com)";
export const OSM_ATTRIBUTION = "Geocoding © OpenStreetMap contributors, ODbL 1.0, https://osm.org/copyright";

function norm(s) {
  return s.toLowerCase().replace(/\xa0/g, " ").replace(/[^a-z0-9äöüß]+/g, " ").replace(/\s+/g, " ").trim();
}

function slug(s) {
  return norm(s).replace(/ä/g, "ae").replace(/ö/g, "oe").replace(/ü/g, "ue").replace(/ß/g, "ss").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
}

function readJson(path, fallback) {
  try { return JSON.parse(readFileSync(path, "utf-8")); } catch { return fallback; }
}

export class RepoGeocoder {
  constructor(dataDir, venues = []) {
    // dataDir = .../data ; caches under data/geocode or data/
    this.postal = { ...readJson(join(dataDir, "postal-centroids.json"), {}), ...readJson(join(dataDir, "geocode", "postal-centroids.json"), {}) };
    this.city = { ...readJson(join(dataDir, "city-centroids.json"), {}), ...readJson(join(dataDir, "geocode", "city-centroids.json"), {}) };
    // venue postal codes with coordinates as extra postal fallback
    for (const v of venues) {
      if (v.postal_code && v.lat != null && v.lon != null && !this.postal[v.postal_code]) {
        this.postal[v.postal_code] = { lat: v.lat, lon: v.lon, n: 1 };
      }
    }
    this.venues = venues;
  }

  async resolvePostal(plz) {
    const hit = this.postal[plz];
    if (hit) return { lat: hit.lat, lon: hit.lon, display: plz };
    // venue in that exact PLZ with coordinates
    const v = this.venues.find((x) => x.postal_code === plz && x.lat != null && x.lon != null);
    if (v) return { lat: v.lat, lon: v.lon, display: `${plz} ${v.city}` };
    return null;
  }

  async resolveAddress(q) {
    const n = norm(q);
    // exact city match
    const cityKey = slug(q);
    const exact = this.city[cityKey] ?? this.city[n];
    if (exact) return { lat: exact.lat, lon: exact.lon, display: exact.name ?? null, candidates: [{ lat: exact.lat, lon: exact.lon, display: exact.name ?? null }] };
    // exact postal match
    if (/^\d{5}$/.test(q.trim())) {
      const plz = await this.resolvePostal(q.trim());
      if (plz) return { ...plz, candidates: [plz] };
    }
    // partial city match -> ambiguity
    const matches = [];
    const seen = new Set();
    for (const [k, v] of Object.entries(this.city)) {
      if (k.includes(cityKey) && cityKey.length >= 3) {
        const id = `${v.name}|${v.lat.toFixed(4)}|${v.lon.toFixed(4)}`;
        if (!seen.has(id)) { seen.add(id); matches.push(v); }
      }
    }
    if (matches.length === 1) return { lat: matches[0].lat, lon: matches[0].lon, display: matches[0].name, candidates: matches };
    if (matches.length > 1) return { ambiguous: true, candidates: matches.map((m) => ({ display: m.name, lat: m.lat, lon: m.lon, state_code: m.state_code })) };
    // venue name match
    const vm = this.venues.filter((v) => norm(v.name_de).includes(n) && v.lat != null);
    if (vm.length === 1) return { lat: vm[0].lat, lon: vm[0].lon, display: vm[0].name_de, candidates: [] };
    if (vm.length > 1) return { ambiguous: true, candidates: vm.slice(0, 10).map((v) => ({ display: v.name_de, lat: v.lat, lon: v.lon, state_code: v.state_code })) };
    return null;
  }
}


const STREET_KW_SRV = new RegExp([
  "straße","strasse","str\\.","\\bstr\\b","weg\\b","weg$","platz","allee","ring\\b","damm","gasse","ufer","chaussee","\\btor\\b","steig","pfad","kamp","markt","street","\\broad\\b","\\blane\\b","avenue","\\bave\\b","boulevard","\\bway\\b",
].join("|"), "i");
function isPurePostal(q) { return /^\d{5}$/.test(String(q).trim()); }
function hasStreetComponent(q) { return /\d/.test(q) || STREET_KW_SRV.test(q) || q.includes(","); }
function normStreetSrv(s) { return norm(s).replace(/\b\d+[a-z]?\b/g, " ").replace(/\b\d{5}\b/g, " ").replace(/\s+/g, " ").trim(); }
function extractStreetName(q) { return normStreetSrv(String(q).split(",")[0].replace(/\b\d{5}\b/g, " ")); }
function streetMatches(c, streetName) {
  if (!streetName) return false;
  const road = normStreetSrv(c.road ?? "");
  if (!road) return false; // missing real street name -> unverified
  return road === streetName || road.includes(streetName) || streetName.includes(road);
}

export class NominatimGeocoder {
  constructor(inner = null, fetchImpl = null) {
    this.inner = inner; // fallback offline geocoder
    this.fetchImpl = fetchImpl ?? ((...args) => fetch(...args));
    this.mem = new Map();
    this.last = 0;
  }
  async _rateLimited() {
    const wait = 1000 - (Date.now() - this.last);
    if (wait > 0) await new Promise((r) => setTimeout(r, wait));
    this.last = Date.now();
  }
  async _query(q) {
    const key = norm(q);
    if (this.mem.has(key)) return this.mem.get(key);
    let result = null;
    try {
      await this._rateLimited();
      const url = NOMINATIM_URL + "?" + new URLSearchParams({ format: "jsonv2", addressdetails: "1", limit: "5", countrycodes: "de", q });
      const res = await this.fetchImpl(url, { headers: { "User-Agent": USER_AGENT, "Accept-Language": "de" } });
      if (res.ok) {
        const data = await res.json();
        result = (Array.isArray(data) ? data : []).map((h) => ({
          // never fill result name with user input; missing name -> null
          display: h.display_name ?? h.name ?? null, lat: Number(h.lat), lon: Number(h.lon),
          name: h.name ?? null, osm_type: h.osm_type, osm_id: h.osm_id, place_rank: h.place_rank,
          state_code: h.address?.["ISO3166-2-lvl4"]?.replace("DE-", "") ?? null,
          // real street name from the result; missing -> street can't be verified
          road: h.address?.road ?? h.address?.pedestrian ?? null,
          house_number: h.address?.house_number ?? null,
        })).filter((c) => Number.isFinite(c.lat) && Number.isFinite(c.lon));
      }
    } catch { result = null; }
    this.mem.set(key, result);
    return result;
  }
  async resolvePostal(plz) {
    const inner = await (this.inner?.resolvePostal(plz) ?? null);
    if (inner) return inner;
    const c = await this._query(`${plz} Deutschland`);
    if (c && c.length) return { lat: c[0].lat, lon: c[0].lon, display: plz };
    return null;
  }
  async resolveAddress(q) {
    const inner = await (this.inner?.resolveAddress(q) ?? null);
    if (inner) return inner;
    // pure German postal code -> postal centroid path, not street verification
    if (isPurePostal(q)) { const plz = await this.resolvePostal(q.trim()); return plz; }
    const c = await this._query(q);
    if (!c || c.length === 0) return null;
    const nq = norm(q);
    const exact = c.filter((x) => norm(x.display ?? "").startsWith(nq) || norm(x.name ?? "") === nq);
    // dedupe distinct places
    const distinct = [];
    const seen = new Set();
    for (const x of c) {
      const id = `${(x.name || x.display || "").toLowerCase()}|${x.lat.toFixed(4)}|${x.lon.toFixed(4)}`;
      if (!seen.has(id)) { seen.add(id); distinct.push(x); }
    }
    // --- street-containing input: require verified real street name; never user-input name; never postal centroid ---
    const streetInput = hasStreetComponent(q) && !isPurePostal(q);
    const streetName = extractStreetName(q);
    if (streetInput) {
      const verified = distinct.filter((x) => streetMatches(x, streetName));
      if (verified.length === 1) return { lat: verified[0].lat, lon: verified[0].lon, display: verified[0].display ?? verified[0].road ?? null, verifiedStreet: true, candidates: verified };
      if (verified.length > 1) return { ambiguous: true, candidates: verified };
      // missing real street name / no match -> NOT verified street (not ok); caller -> 422, not same point
      return null;
    }
    if (distinct.length === 1 || exact.length >= 1) {
      const top = (exact[0] ?? distinct[0]);
      return { lat: top.lat, lon: top.lon, display: top.display ?? top.name ?? null, candidates: distinct };
    }
    return { ambiguous: true, candidates: distinct };
  }
}

export function makeGeocoder(dataDir, venues, { network = true } = {}) {
  const repo = new RepoGeocoder(dataDir, venues);
  if (!network) return repo;
  return new NominatimGeocoder(repo);
}
