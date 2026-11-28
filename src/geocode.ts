// Client-side location resolution for the Chinese page.
// Works OFFLINE from shipped caches + snapshot; optional OSM Nominatim fallback
// in the browser (1 req/sec, Germany scope, attribution); tests stay offline.
//
// Postal-centroid rule (docs/UPGRADE-PLAN.md §3/§4): a POSTAL-CODE CENTROID may
// ONLY be used for a PURE postal-code query, or when the user explicitly picks a
// city/postal candidate. A query containing a STREET is NEVER silently resolved
// to the postal centroid: the street must be geocoded AND match a verified
// street name, or be a known venue address, else it enters `ambiguous` /
// `unverified`, prompting the user to use postal code, city, or geolocation.

export interface LatLon { lat: number; lon: number }
export interface Candidate { display: string | null; lat: number; lon: number; state_code?: string | null; road?: string | null; houseNumber?: string | null }
export interface VenueLite {
  id: string; name_de: string; city: string; postal_code: string | null;
  lat: number | null; lon: number | null; full_address: string; state_code: string; street_address?: string | null;
}
export type Resolution =
  | { kind: "empty" }
  | { kind: "ok"; point: LatLon | null; display: string; via: string; verifiedStreet?: boolean; note?: string }
  | { kind: "ambiguous"; candidates: Candidate[]; message?: string }
  | { kind: "unverified"; message: string; query: string; candidates?: Candidate[]; suggestion?: string }
  | { kind: "not_found"; message: string };

export const OSM_ATTRIBUTION =
  "地理编码：OpenStreetMap Nominatim；数据 © OpenStreetMap contributors，ODbL 1.0 (https://osm.org/copyright)";

const POSTAL_RE = /^\d{5}$/;

// German + generic street keywords; presence => input contains a street.
const STREET_KW = new RegExp(
  [
    "straße", "strasse", "str\\.", "\\bstr\\b", "\\bstr$", "straße", "weg\\b", "weg$", "platz", "allee", "ring\\b",
    "damm", "gasse", "ufer", "chaussee", "\\btor\\b", "steig", "pfad", "kamp", "markt", "steig",
    "street", "\\broad\\b", "\\brd\\b", "\\blane\\b", "avenue", "\\bave\\b", "\\bblvd\\b", "boulevard", "\\bway\\b",
  ].join("|"),
  "i"
);

export function slug(s: string): string {
  return s.toLowerCase().replace(/\xa0/g, " ")
    .replace(/ä/g, "ae").replace(/ö/g, "oe").replace(/ü/g, "ue").replace(/ß/g, "ss")
    .replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
}
function norm(s: string): string {
  return s.toLowerCase().replace(/\xa0/g, " ").replace(/[^a-z0-9äöüß]+/g, " ").replace(/\s+/g, " ").trim();
}
/** Street name without house number, normalized. */
function normStreet(s: string): string {
  return norm(s)
    .replace(/\b\d+[a-z]?\b/g, " ") // house numbers
    .replace(/\b\d{5}\b/g, " ")
    .replace(/\s+/g, " ").trim();
}
/** Is the input ONLY a city name (no digit, no street keyword, no comma)? */
function isCityOnlyQuery(q: string): boolean {
  return !/\d/.test(q) && !STREET_KW.test(q) && !q.includes(",");
}
/** Does the input contain a street component? */
function hasStreetComponent(q: string): boolean {
  return /\d/.test(q) || STREET_KW.test(q) || q.includes(",");
}
/** Extract street part (before comma / city / postal), normalized, without house number. */
function extractStreetName(q: string): string {
  // part before first comma; strip trailing city + postal + house number
  let s = q.split(",")[0];
  s = s.replace(/\b\d{5}\b/g, " "); // postal
  return normStreet(s);
}
function extractHouseNumber(q: string): string | null {
  const m = q.split(",")[0].match(/\b(\d+)\s*[a-zA-Z]?\b/);
  return m ? m[1] : null;
}
function extractPostalInAddress(q: string): string | null {
  const m = q.match(/\b\d{5}\b/); return m ? m[0] : null;
}
function extractCityInAddress(q: string): string | null {
  const parts = q.split(",").map((p) => p.trim()).filter(Boolean);
  for (const p of parts.slice(1)) {
    const cleaned = p.replace(/\b\d{5}\b/g, "").trim();
    if (cleaned) return cleaned;
  }
  // trailing city in same segment as postal, e.g. "Str. 1 10781 Berlin"
  const m = q.match(/\b\d{5}\b\s+([A-Za-zÄÖÜäöüß][\wÄÖÜäöüß.\- ]+)$/);
  return m ? m[1].trim() : null;
}

export interface GeoCaches {
  postal: Record<string, { lat: number; lon: number; n?: number }>;
  city: Record<string, { name: string; lat: number; lon: number; n?: number; state_code?: string }>;
}

export interface ResolveOptions {
  caches: GeoCaches;
  venues: VenueLite[];
  fetchImpl?: typeof fetch;
  allowNetwork?: boolean;
}

export async function resolveQuery(rawQuery: string, opts: ResolveOptions): Promise<Resolution> {
  const q = (rawQuery ?? "").replace(/\xa0/g, " ").trim();
  if (!q) return { kind: "empty" };

  // --- pure 5-digit German postal code -> postal centroid (allowed) ---
  if (POSTAL_RE.test(q)) return resolvePostalOnly(q, opts);

  // --- street-containing input -> street verification (NOT postal centroid) ---
  if (hasStreetComponent(q)) return resolveStreetAddress(q, opts);

  // --- pure city name (no digit, no street, no comma) -> city/venue match ---
  return resolveCityOnly(q, opts);
}

async function resolvePostalOnly(plz: string, opts: ResolveOptions): Promise<Resolution> {
  const hit = opts.caches.postal[plz];
  if (hit) return { kind: "ok", point: { lat: hit.lat, lon: hit.lon }, display: plz, via: "postal_code" };
  const v = opts.venues.find((x) => x.postal_code === plz && x.lat != null && x.lon != null);
  if (v) return { kind: "ok", point: { lat: v.lat!, lon: v.lon! }, display: `${plz} ${v.city}`, via: "postal_code" };
  // pure postal not in cache -> network geocode the POSTAL (still a pure-postal query)
  const online = await tryNominatimPostal(plz, opts);
  if (online) return online;
  return { kind: "not_found", message: `邮编 ${plz} 无法定位。请检查邮编，或改用城市名 / 完整地址 / 使用我的位置。` };
}

async function resolveCityOnly(q: string, opts: ResolveOptions): Promise<Resolution> {
  const nq = norm(q); const cityKey = slug(q);
  const exactCity = opts.caches.city[cityKey];
  if (exactCity) return { kind: "ok", point: { lat: exactCity.lat, lon: exactCity.lon }, display: exactCity.name, via: "city" };

  const exactVenue = opts.venues.filter((v) => norm(v.name_de) === nq);
  if (exactVenue.length === 1 && exactVenue[0].lat != null) {
    return { kind: "ok", point: { lat: exactVenue[0].lat!, lon: exactVenue[0].lon! }, display: exactVenue[0].name_de, via: "venue" };
  }

  const cityMatches = collectCityMatches(opts.caches.city, nq);
  if (cityMatches.length === 1) return { kind: "ok", point: { lat: cityMatches[0].lat, lon: cityMatches[0].lon }, display: cityMatches[0].display ?? "", via: "city" };
  if (cityMatches.length > 1) return { kind: "ambiguous", candidates: cityMatches, message: "城市/地点不够明确，请选择候选。" };

  // network geocoding for a city name (no street to verify)
  const online = await queryNominatim(q, opts);
  if (online.length === 1) { const t = online[0]; return { kind: "ok", point: { lat: t.lat, lon: t.lon }, display: t.display ?? q, via: "city" }; }
  if (online.length > 1) {
    // pure city query ambiguity: multiple distinct places
    const exact = online.filter((c) => norm(c.display ?? "").startsWith(nq));
    if (exact.length === 1) { const t = exact[0]; return { kind: "ok", point: { lat: t.lat, lon: t.lon }, display: t.display ?? q, via: "city" }; }
    return { kind: "ambiguous", candidates: online, message: "地点不够明确，请选择候选。" };
  }
  return { kind: "not_found", message: `找不到“${q}”。请检查拼写，改用城市名或 5 位邮编。` };
}

async function resolveStreetAddress(q: string, opts: ResolveOptions): Promise<Resolution> {
  const streetName = extractStreetName(q);
  const house = extractHouseNumber(q);
  const plz = extractPostalInAddress(q);
  const city = extractCityInAddress(q);

  // --- known venue address match (offline-verified street) ---
  const venueMatch = matchVenueStreet(opts.venues, streetName, house, plz, city);
  if (venueMatch.length === 1) {
    const v = venueMatch[0];
    return { kind: "ok", point: { lat: v.lat!, lon: v.lon! }, display: v.full_address ?? q, via: "address", verifiedStreet: true };
  }
  if (venueMatch.length > 1) {
    return { kind: "ambiguous", message: "地址不够明确，请选择候选。", candidates: venueMatch.map((v) => ({ display: v.full_address, lat: v.lat!, lon: v.lon!, state_code: v.state_code })) };
  }

  // --- network geocoding + STRICT street-name verification ---
  if (opts.allowNetwork) {
    const cands = await queryNominatim(q, opts);
    const verified = cands.filter((c) => streetMatches(c, streetName));
    if (verified.length === 1) { const t = verified[0]; return { kind: "ok", point: { lat: t.lat, lon: t.lon }, display: t.display ?? t.road ?? q, via: "address", verifiedStreet: true }; }
    if (verified.length > 1) return { kind: "ambiguous", message: "地址不够明确，请选择候选。", candidates: verified };
    // geocoder returned something but street name doesn't match -> unverified
    if (cands.length > 0) {
      return { kind: "unverified", query: q, candidates: cands, message: "街道无法核验：地理编码结果与输入街道名不一致。请改用 5 位邮编、城市名，或使用我的位置。", suggestion: plz ? `可改用纯邮编 ${plz}` : "可改用纯邮编或城市名" };
    }
    return { kind: "not_found", message: `找不到“${q}”。请检查街道拼写，或改用 5 位邮编 / 城市名 / 使用我的位置。` };
  }

  // offline + no verified known venue -> UNVERIFIED (NOT postal centroid!)
  return {
    kind: "unverified", query: q,
    message: `街道“${q}”无法离线核验，不会把它当成邮编中心。请改用 5 位邮编${plz ? `（如 ${plz}）` : ""}、城市名，或使用我的位置。`,
    suggestion: plz ? `可改用纯邮编 ${plz}` : "可改用纯邮编或城市名",
  };
}

function matchVenueStreet(venues: VenueLite[], streetName: string, house: string | null, plz: string | null, city: string | null): VenueLite[] {
  if (!streetName) return [];
  return venues.filter((v) => {
    if (v.lat == null || v.lon == null) return false;
    const vStreet = normStreet(v.street_address ?? v.full_address ?? "");
    if (vStreet !== streetName && !vStreet.includes(streetName) && !streetName.includes(vStreet)) return false;
    // house number must agree if user gave one
    if (house) {
      const vHouse = (v.street_address ?? "").match(/\b(\d+)\s*[a-zA-Z]?\b/)?.[1] ?? null;
      if (vHouse && vHouse !== house) return false;
    }
    if (plz && v.postal_code && v.postal_code !== plz) return false;
    if (city && norm(v.city) !== norm(city) && !norm(v.city).includes(norm(city))) return false;
    return true;
  });
}

function streetMatches(c: Candidate, streetName: string): boolean {
  if (!streetName) return false;
  // verified street REQUIRES an actual street name from the result; never user input;
  // a result missing the street name is always UNVERIFIED.
  const road = normStreet(c.road ?? "");
  if (!road) return false;
  return road === streetName || road.includes(streetName) || streetName.includes(road);
}

function collectCityMatches(city: GeoCaches["city"], nq: string): Candidate[] {
  if (nq.length < 3) return [];
  const out: Candidate[] = []; const seen = new Set<string>();
  for (const v of Object.values(city)) {
    if (norm(v.name).includes(nq) || slug(v.name).includes(slug(nq))) {
      const id = `${v.name}|${v.lat.toFixed(4)}|${v.lon.toFixed(4)}`;
      if (!seen.has(id)) { seen.add(id); out.push({ display: v.name, lat: v.lat, lon: v.lon, state_code: v.state_code ?? null }); }
    }
  }
  return out;
}

async function tryNominatimPostal(plz: string, opts: ResolveOptions): Promise<Resolution | null> {
  if (!opts.allowNetwork) return null;
  const cands = await queryNominatim(`${plz} Deutschland`, opts);
  if (cands.length) { const t = cands[0]; return { kind: "ok", point: { lat: t.lat, lon: t.lon }, display: plz, via: "postal_code" }; }
  return null;
}

let lastNominatim = 0;
async function queryNominatim(q: string, opts: ResolveOptions): Promise<Candidate[]> {
  if (!opts.allowNetwork) return [];
  const f = opts.fetchImpl ?? (globalThis.fetch?.bind(globalThis));
  if (!f) return [];
  try {
    const wait = 1000 - (Date.now() - lastNominatim);
    if (wait > 0) await new Promise((r) => setTimeout(r, wait));
    lastNominatim = Date.now();
    const url = "https://nominatim.openstreetmap.org/search?" + new URLSearchParams({ format: "jsonv2", addressdetails: "1", limit: "5", countrycodes: "de", q });
    const res = await f(url, { headers: { Accept: "application/json" } });
    if (!res.ok) return [];
    const data = (await res.json()) as any[];
    const cands: Candidate[] = (Array.isArray(data) ? data : [])
      .map((h) => ({
        display: h.display_name ?? h.name ?? null, lat: Number(h.lat), lon: Number(h.lon),
        state_code: h.address?.["ISO3166-2-lvl4"]?.replace("DE-", "") ?? null,
        road: h.address?.road ?? h.address?.pedestrian ?? null, houseNumber: h.address?.house_number ?? null,
      }))
      .filter((c) => Number.isFinite(c.lat) && Number.isFinite(c.lon));
    // dedupe distinct places
    const distinct: Candidate[] = []; const seen = new Set<string>();
    for (const c of cands) { const id = `${norm(c.display ?? "")}|${c.lat.toFixed(4)}|${c.lon.toFixed(4)}`; if (!seen.has(id)) { seen.add(id); distinct.push(c); } }
    return distinct;
  } catch { return []; }
}

export function haversineKm(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const R = 6371.0088; const toRad = (d: number) => (d * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1); const dLon = toRad(lon2 - lon1);
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(a)));
}

export function sortVenues<T extends { lat: number | null; lon: number | null; id: string; name_de: string }>(
  venues: T[], point: LatLon | null, mode: "distance" | "name"
): Array<T & { distanceKm: number | null }> {
  const withDist = venues.map((v) => ({
    ...v,
    distanceKm: point && v.lat != null && v.lon != null ? haversineKm(point.lat, point.lon, v.lat, v.lon) : null,
  }));
  if (mode === "name") {
    withDist.sort((a, b) => a.name_de.localeCompare(b.name_de, "de") || a.id.localeCompare(b.id));
  } else {
    withDist.sort((a, b) => {
      if (a.distanceKm == null && b.distanceKm == null) return a.id.localeCompare(b.id);
      if (a.distanceKm == null) return 1; if (b.distanceKm == null) return -1;
      if (a.distanceKm !== b.distanceKm) return a.distanceKm - b.distanceKm;
      return a.id.localeCompare(b.id);
    });
  }
  return withDist;
}
