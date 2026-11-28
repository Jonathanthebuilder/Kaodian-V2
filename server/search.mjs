// Pure search logic for GET /v1/venues/search (no I/O).
export const RANKING_BASIS = "straight_line_distance_km";
export const WARNING_EXAM_DATES = "EXAM_DATES_NOT_IN_SOURCE";
export const DEFAULT_LIMIT = 10;
export const MAX_LIMIT = 50;

// Germany bounding box (generous margin); location is restricted to Germany.
export const GERMANY_BBOX = { minLat: 47.2, maxLat: 55.2, minLon: 5.8, maxLon: 15.3 };

const EARTH_RADIUS_KM = 6371.0088;

export function haversineKm(lat1, lon1, lat2, lon2) {
  const toRad = (d) => (d * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLon = toRad(lon2 - lon1);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
  return 2 * EARTH_RADIUS_KM * Math.asin(Math.min(1, Math.sqrt(a)));
}

export function roundKm(km) {
  return Math.round(km * 100) / 100;
}

const POSTAL_RE = /^\d{5}$/;
const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

function isRealIsoDate(s) {
  if (!ISO_DATE_RE.test(s)) return false;
  const d = new Date(s + "T00:00:00Z");
  if (Number.isNaN(d.getTime())) return false;
  return d.toISOString().slice(0, 10) === s;
}

function inGermany(lat, lon) {
  return lat >= GERMANY_BBOX.minLat && lat <= GERMANY_BBOX.maxLat &&
    lon >= GERMANY_BBOX.minLon && lon <= GERMANY_BBOX.maxLon;
}

function err(status, code, message) {
  return { ok: false, status, error: code, message };
}

/** Validate query params. Returns {ok:true, params} or {ok:false,status:400,error,message}. */
export function parseSearchParams(searchParams) {
  const get = (k) => {
    const v = searchParams.get(k);
    return v == null ? null : v;
  };

  const address = get("address");
  const postal = get("postal_code");
  const latS = get("lat");
  const lonS = get("lon");

  const hasAddress = address != null && address.trim() !== "";
  const hasPostal = postal != null && postal.trim() !== "";
  const hasLat = latS != null && latS.trim() !== "";
  const hasLon = lonS != null && lonS.trim() !== "";

  // a bare 'address=' or 'postal_code=' empty value is invalid
  if (address != null && !hasAddress) return err(400, "INVALID_LOCATION", "address must not be empty");
  if (postal != null && !hasPostal) return err(400, "INVALID_POSTAL_CODE", "postal_code must not be empty");

  // lat+lon must come as a pair
  if (hasLat !== hasLon) return err(400, "INVALID_COORDINATES", "lat and lon must be provided together");

  const kinds = [];
  if (hasAddress) kinds.push("address");
  if (hasPostal) kinds.push("postal_code");
  if (hasLat && hasLon) kinds.push("latlon");

  if (kinds.length === 0) return err(400, "MISSING_LOCATION", "exactly one of address, postal_code, or lat+lon is required");
  if (kinds.length > 1) return err(400, "CONFLICTING_LOCATION", "address, postal_code, and lat+lon are mutually exclusive; pick one");

  const params = { kind: kinds[0], address: null, postal_code: null, lat: null, lon: null };

  if (kinds[0] === "address") {
    params.address = address.trim();
  } else if (kinds[0] === "postal_code") {
    const p = postal.trim();
    if (!POSTAL_RE.test(p)) return err(400, "INVALID_POSTAL_CODE", `invalid German postal code: ${postal}`);
    params.postal_code = p;
  } else {
    const lat = Number(latS.trim());
    const lon = Number(lonS.trim());
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) return err(400, "INVALID_COORDINATES", "lat/lon must be finite numbers");
    if (lat < -90 || lat > 90 || lon < -180 || lon > 180) return err(400, "INVALID_COORDINATES", "lat/lon out of range");
    if (!inGermany(lat, lon)) return err(400, "LOCATION_NOT_IN_GERMANY", "location is restricted to Germany");
    params.lat = lat; params.lon = lon;
  }

  // optional date pair
  const fromDate = get("from_date");
  const toDate = get("to_date");
  const hasFrom = fromDate != null && fromDate.trim() !== "";
  const hasTo = toDate != null && toDate.trim() !== "";
  if (fromDate != null && !hasFrom) return err(400, "INVALID_DATE", "from_date must not be empty");
  if (toDate != null && !hasTo) return err(400, "INVALID_DATE", "to_date must not be empty");
  if (hasFrom !== hasTo) return err(400, "INVALID_DATE_PAIR", "from_date and to_date must be provided together");
  if (hasFrom && hasTo) {
    const f = fromDate.trim(); const t = toDate.trim();
    if (!isRealIsoDate(f) || !isRealIsoDate(t)) return err(400, "INVALID_DATE", "dates must be ISO 8601 YYYY-MM-DD real calendar dates");
    if (f > t) return err(400, "INVALID_DATE_RANGE", "from_date must not be after to_date");
    params.from_date = f; params.to_date = t;
  }

  const maxD = get("max_distance_km");
  if (maxD != null && maxD.trim() !== "") {
    const n = Number(maxD.trim());
    if (!Number.isFinite(n) || n <= 0) return err(400, "INVALID_MAX_DISTANCE", "max_distance_km must be a positive number");
    params.max_distance_km = n;
  } else if (maxD != null && maxD.trim() === "" && maxD !== null) {
    // 'max_distance_km=' empty -> invalid
    return err(400, "INVALID_MAX_DISTANCE", "max_distance_km must be a positive number");
  } else {
    params.max_distance_km = null;
  }

  // optional: only venues verified to support BOTH online registration AND online payment
  const online = get("online_registration_payment");
  if (online != null) {
    const v = online.trim();
    if (v === "") return err(400, "INVALID_ONLINE_REGISTRATION_PAYMENT", "online_registration_payment must be 'verified'");
    if (v !== "verified") {
      return err(400, "INVALID_ONLINE_REGISTRATION_PAYMENT", "online_registration_payment only accepts 'verified'; unknown is never treated as verified");
    }
    params.online_registration_payment = "verified";
  } else {
    params.online_registration_payment = null;
  }

  const limitS = get("limit");
  if (limitS != null && limitS.trim() !== "") {
    if (!/^\d+$/.test(limitS.trim())) return err(400, "INVALID_LIMIT", "limit must be an integer 1-50");
    const n = Number(limitS.trim());
    if (n < 1 || n > MAX_LIMIT) return err(400, "INVALID_LIMIT", "limit must be an integer 1-50");
    params.limit = n;
  } else if (limitS != null && limitS.trim() === "") {
    return err(400, "INVALID_LIMIT", "limit must be an integer 1-50");
  } else {
    params.limit = DEFAULT_LIMIT;
  }

  params.from_date = params.from_date ?? null;
  params.to_date = params.to_date ?? null;
  return { ok: true, params };
}

/** Resolve a location to a query point. Returns {ok,point} | {ambiguous,candidates} | {ok:false}. */
export async function resolveLocation(loc, geocoder) {
  if (loc.kind === "latlon") return { ok: true, point: { lat: loc.lat, lon: loc.lon }, display: `${loc.lat},${loc.lon}` };
  if (loc.kind === "postal_code") {
    const r = await geocoder.resolvePostal(loc.postal_code);
    if (!r) return { ok: false, error: "GEOCODE_FAILED", message: `could not resolve postal code ${loc.postal_code}` };
    return { ok: true, point: { lat: r.lat, lon: r.lon }, display: r.display ?? loc.postal_code, resolved: r };
  }
  const r = await geocoder.resolveAddress(loc.address);
  if (!r) return { ok: false, error: "GEOCODE_FAILED", message: `could not geocode address in Germany: ${loc.address}` };
  if (r.ambiguous) return { ok: false, ambiguous: true, candidates: r.candidates ?? [] };
  // never use user input to fill result name; require a real result name/point
  if (r.lat == null || r.lon == null || !Number.isFinite(r.lat) || !Number.isFinite(r.lon)) {
    return { ok: false, error: "GEOCODE_FAILED", message: `unverified location: ${loc.address}` };
  }
  return { ok: true, point: { lat: r.lat, lon: r.lon }, display: r.display ?? null, resolved: r };
}

function onlineStatus(v) {
  const s = v?.online_registration_payment;
  if (typeof s === "string") return s;
  return s?.status === "verified" ? "verified" : "unknown";
}

function venueToResult(v, queryPoint) {
  let distance = null;
  if (queryPoint && v.lat != null && v.lon != null) {
    distance = roundKm(haversineKm(queryPoint.lat, queryPoint.lon, v.lat, v.lon));
  }
  const online = v.online_registration_payment && typeof v.online_registration_payment === "object"
    ? v.online_registration_payment
    : {};
  return {
    id: v.id,
    name: v.name_de,
    address: v.full_address ?? v.street_address,
    postal_code: v.postal_code ?? null,
    state: v.state_code,
    operator: v.operator_name ?? v.name_de,
    distance_km: distance,
    official_registration_url: v.official_registration_url ?? v.registration_url ?? null,
    provider_url: v.provider_url ?? null,
    provider_url_verified_at: v.provider_url_evidence?.verified_at ?? null,
    online_registration_payment: onlineStatus(v),
    registration_evidence_url: online.registration_evidence_url ?? null,
    payment_evidence_url: online.payment_evidence_url ?? null,
    registration_quotes: Array.isArray(online.registration_quotes) ? online.registration_quotes : [],
    payment_quotes: Array.isArray(online.payment_quotes) ? online.payment_quotes : [],
    online_registration_payment_verified_at: online.verified_at ?? null,
    online_registration_payment_why_url_belongs: online.why_url_belongs ?? null,
    source_url: v.source_file_url,
    source_document_date: v.source_document_date ?? null,
    source_retrieved_at: v.retrieved_at ?? v.source_retrieved_at ?? null,
    date_fit: "unknown",
  };
}

/**
 * Core search. Pure.
 * opts: {queryPoint, limit, maxDistanceKm, fromDate, toDate, onlineRegistrationPayment}
 */
export function searchVenues(venues, opts = {}) {
  const queryPoint = opts.queryPoint ?? null;
  const limit = opts.limit ?? DEFAULT_LIMIT;
  const maxDistanceKm = opts.maxDistanceKm ?? null;
  const hasDateRange = Boolean(opts.fromDate && opts.toDate);
  const onlyVerifiedOnline = opts.onlineRegistrationPayment === "verified";

  const scored = venues.map((v) => {
    const hasCoords = v.lat != null && v.lon != null;
    let distance = null;
    if (queryPoint && hasCoords) distance = haversineKm(queryPoint.lat, queryPoint.lon, v.lat, v.lon);
    return { v, hasCoords, distance };
  });

  const excluded = { no_coordinates: 0, beyond_max_distance: 0, not_online_registration_payment: 0 };

  let filtered = scored;
  // filter BEFORE sorting and limit; unknown never mixes into a verified-only result
  if (onlyVerifiedOnline) {
    filtered = scored.filter((s) => {
      if (onlineStatus(s.v) === "verified") return true;
      excluded.not_online_registration_payment++;
      return false;
    });
  }
  if (maxDistanceKm != null) {
    filtered = filtered.filter((s) => {
      if (!s.hasCoords || s.distance == null) { excluded.no_coordinates++; return false; }
      if (s.distance > maxDistanceKm) { excluded.beyond_max_distance++; return false; }
      return true;
    });
  }

  // distance asc; no-coordinate last; stable id tiebreak
  filtered.sort((a, b) => {
    if (a.distance == null && b.distance == null) return a.v.id < b.v.id ? -1 : a.v.id > b.v.id ? 1 : 0;
    if (a.distance == null) return 1;
    if (b.distance == null) return -1;
    if (a.distance !== b.distance) return a.distance - b.distance;
    return a.v.id < b.v.id ? -1 : a.v.id > b.v.id ? 1 : 0;
  });

  const results = filtered.slice(0, limit).map((s) => venueToResult(s.v, queryPoint));

  const warnings = [WARNING_EXAM_DATES]; // BAMF tables never contain exam dates
  // truthful: no exam dates anywhere; date request never filters
  if (hasDateRange) { /* already in warnings */ }
  if (onlyVerifiedOnline) warnings.push("ONLINE_REGISTRATION_PAYMENT_FILTER_APPLIED");
  if (results.length === 0) warnings.push("NO_RESULTS");
  if (maxDistanceKm != null) {
    if (excluded.no_coordinates > 0) warnings.push(`VENUES_WITHOUT_COORDINATES_EXCLUDED_BY_MAX_DISTANCE:${excluded.no_coordinates}`);
    if (excluded.beyond_max_distance > 0) warnings.push(`VENUES_BEYOND_MAX_DISTANCE_EXCLUDED:${excluded.beyond_max_distance}`);
    if (excluded.no_coordinates > 0) warnings.push("MAX_DISTANCE_ONLY_APPLIED_TO_VENUES_WITH_COORDINATES");
  } else if (filtered.some((s) => !s.hasCoords)) {
    warnings.push("VENUES_WITHOUT_COORDINATES_SORTED_LAST");
  }

  return {
    results,
    warnings,
    date_constraint_applied: false,
    ranking_basis: RANKING_BASIS,
    excluded,
    total_considered: venues.length,
  };
}
