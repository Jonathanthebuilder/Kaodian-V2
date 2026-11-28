// Client-side location resolution for the Chinese page.
// Works OFFLINE from shipped caches + snapshot; optional OSM Nominatim fallback
// in the browser (1 req/sec, Germany scope, attribution); tests stay offline.

export interface LatLon { lat: number; lon: number }
export interface Candidate { display: string; lat: number; lon: number; state_code?: string | null }
export interface VenueLite {
  id: string; name_de: string; city: string; postal_code: string | null;
  lat: number | null; lon: number | null; full_address: string; state_code: string;
}
export type Resolution =
  | { kind: "empty" }
  | { kind: "ok"; point: LatLon | null; display: string; via: string; note?: string }
  | { kind: "ambiguous"; candidates: Candidate[] }
  | { kind: "not_found"; message: string };

export const OSM_ATTRIBUTION =
  "地理编码：OpenStreetMap Nominatim；数据 © OpenStreetMap contributors，ODbL 1.0 (https://osm.org/copyright)";

const POSTAL_RE = /^\d{5}$/;

export function slug(s: string): string {
  return s.toLowerCase().replace(/\xa0/g, " ")
    .replace(/ä/g, "ae").replace(/ö/g, "oe").replace(/ü/g, "ue").replace(/ß/g, "ss")
    .replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
}
function norm(s: string): string {
  return s.toLowerCase().replace(/\xa0/g, " ").replace(/[^a-z0-9äöüß]+/g, " ").replace(/\s+/g, " ").trim();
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

  const postalMatch = q.match(/\b\d{5}\b/);
  const standalonePostal = POSTAL_RE.test(q) ? q : (postalMatch ? postalMatch[0] : null);

  // 1) standalone German postal code
  if (standalonePostal) {
    const hit = opts.caches.postal[standalonePostal];
    if (hit) return { kind: "ok", point: { lat: hit.lat, lon: hit.lon }, display: standalonePostal, via: "postal_code" };
    const v = opts.venues.find((x) => x.postal_code === standalonePostal && x.lat != null && x.lon != null);
    if (v) return { kind: "ok", point: { lat: v.lat!, lon: v.lon! }, display: `${standalonePostal} ${v.city}`, via: "postal_code" };
    // embedded postal inside a longer address -> try city/venue, then network
    if (POSTAL_RE.test(q)) {
      const online = await tryNominatim(q, opts);
      return online ?? { kind: "not_found", message: `邮编 ${q} 无法定位。请检查邮编，或改用城市名 / 完整地址。` };
    }
  }

  const nq = norm(q);
  const cityKey = slug(q);

  // 2) exact city match (also "City (detail)" prefix)
  const exactCity = opts.caches.city[cityKey];
  if (exactCity) return { kind: "ok", point: { lat: exactCity.lat, lon: exactCity.lon }, display: exactCity.name, via: "city" };

  // 3) exact venue name match
  const exactVenue = opts.venues.filter((v) => norm(v.name_de) === nq);
  if (exactVenue.length === 1 && exactVenue[0].lat != null) {
    return { kind: "ok", point: { lat: exactVenue[0].lat!, lon: exactVenue[0].lon! }, display: exactVenue[0].name_de, via: "venue" };
  }

  // 4) partial city match -> ambiguous candidates
  const cityMatches = collectCityMatches(opts.caches.city, nq);
  if (cityMatches.length === 1) return { kind: "ok", point: { lat: cityMatches[0].lat, lon: cityMatches[0].lon }, display: cityMatches[0].display, via: "city" };
  if (cityMatches.length > 1) return { kind: "ambiguous", candidates: cityMatches };

  // 5) optional network geocoding (Nominatim, Germany, 1/sec)
  const online = await tryNominatim(q, opts);
  if (online) return online;

  return { kind: "not_found", message: `找不到“${q}”。请检查拼写，改用城市名或 5 位邮编，或从候选中选择。` };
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

let lastNominatim = 0;
async function tryNominatim(q: string, opts: ResolveOptions): Promise<Resolution | null> {
  if (!opts.allowNetwork) return null;
  const f = opts.fetchImpl ?? (globalThis.fetch?.bind(globalThis));
  if (!f) return null;
  try {
    const wait = 1000 - (Date.now() - lastNominatim);
    if (wait > 0) await new Promise((r) => setTimeout(r, wait));
    lastNominatim = Date.now();
    const url = "https://nominatim.openstreetmap.org/search?" + new URLSearchParams({
      format: "jsonv2", addressdetails: "1", limit: "5", countrycodes: "de", q,
    });
    const res = await f(url, { headers: { Accept: "application/json" } });
    if (!res.ok) return null;
    const data = (await res.json()) as any[];
    const cands: Candidate[] = (Array.isArray(data) ? data : [])
      .map((h) => ({ display: h.display_name ?? h.name ?? q, lat: Number(h.lat), lon: Number(h.lon), state_code: h.address?.["ISO3166-2-lvl4"]?.replace("DE-", "") ?? null }))
      .filter((c) => Number.isFinite(c.lat) && Number.isFinite(c.lon));
    if (cands.length === 0) return null;
    const nq = norm(q);
    const exact = cands.filter((c) => norm(c.display).startsWith(nq));
    // dedupe distinct
    const distinct: Candidate[] = []; const seen = new Set<string>();
    for (const c of cands) { const id = `${norm(c.display)}|${c.lat.toFixed(4)}|${c.lon.toFixed(4)}`; if (!seen.has(id)) { seen.add(id); distinct.push(c); } }
    if (distinct.length === 1 || exact.length >= 1) { const t = exact[0] ?? distinct[0]; return { kind: "ok", point: { lat: t.lat, lon: t.lon }, display: t.display, via: "address" }; }
    return { kind: "ambiguous", candidates: distinct };
  } catch { return null; }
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
