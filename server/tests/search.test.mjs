import { test } from "node:test";
import assert from "node:assert/strict";
import { haversineKm, searchVenues, parseSearchParams, resolveLocation } from "../search.mjs";

const BERLIN = { lat: 52.52, lon: 13.405 };

function venue(over = {}) {
  return {
    id: "be-vhs-1", name_de: "VHS Berlin", operator_name: "VHS Berlin",
    state_code: "BE", city: "Berlin", postal_code: "10781",
    street_address: "Barbarossaplatz 5", full_address: "Barbarossaplatz 5, 10781 Berlin",
    phone: "030", email: "a@b.de", lat: 52.4923, lon: 13.3498,
    registration_url: null, provider_url: null,
    source_page_url: "https://www.bamf.de/p", source_file_url: "https://www.bamf.de/f.xlsx",
    source_sheet: "Tabelle1", source_row: 11, source_document_date: "2026-09-11",
    retrieved_at: "2026-11-28", source_retrieved_at: "2026-11-28", source_sha256: "x",
    ...over,
  };
}

test("haversine: identical point is 0; Berlin-Munich ~504km", () => {
  assert.equal(haversineKm(52.5, 13.4, 52.5, 13.4), 0);
  const d = haversineKm(52.52, 13.405, 48.1351, 11.582);
  assert.ok(d > 480 && d < 530, `got ${d}`);
});

test("results sorted by distance asc then id; no-coordinate venues last", () => {
  const venues = [
    venue({ id: "far", lat: 50.0, lon: 8.0 }),
    venue({ id: "nocoord", lat: null, lon: null }),
    venue({ id: "near", lat: 52.5, lon: 13.4 }),
    venue({ id: "nocoord-a", lat: null, lon: null }),
  ];
  const { results } = searchVenues(venues, { queryPoint: BERLIN, limit: 10 });
  assert.deepEqual(results.map((r) => r.id), ["near", "far", "nocoord", "nocoord-a"]);
  assert.equal(results[0].distance_km != null, true);
  assert.equal(results.find((r) => r.id === "nocoord").distance_km, null);
});

test("tie on distance broken by stable id order", () => {
  const venues = [venue({ id: "b", lat: 52.5, lon: 13.4 }), venue({ id: "a", lat: 52.5, lon: 13.4 })];
  const { results } = searchVenues(venues, { queryPoint: BERLIN, limit: 10 });
  assert.deepEqual(results.map((r) => r.id), ["a", "b"]);
});

test("distance is spherical straight-line km and recomputable", () => {
  const { results } = searchVenues([venue({ lat: 52.5, lon: 13.4 })], { queryPoint: BERLIN, limit: 1 });
  const expect = haversineKm(BERLIN.lat, BERLIN.lon, 52.5, 13.4);
  assert.ok(Math.abs(results[0].distance_km - expect) < 0.02);
});

test("max_distance_km excludes beyond-limit AND no-coordinate venues, reports reason", () => {
  const venues = [
    venue({ id: "near", lat: 52.5, lon: 13.4 }),
    venue({ id: "far", lat: 50.0, lon: 8.0 }),
    venue({ id: "nocoord", lat: null, lon: null }),
  ];
  const { results, excluded, warnings } = searchVenues(venues, { queryPoint: BERLIN, limit: 10, maxDistanceKm: 10 });
  assert.deepEqual(results.map((r) => r.id), ["near"]);
  assert.equal(excluded.beyond_max_distance, 1);
  assert.equal(excluded.no_coordinates, 1);
  assert.ok(warnings.some((w) => w.includes("MAX_DISTANCE")));
});

test("no-coordinate venues not excluded when max_distance_km unset", () => {
  const venues = [venue({ id: "nocoord", lat: null, lon: null }), venue({ id: "near" })];
  const { results, excluded } = searchVenues(venues, { queryPoint: BERLIN, limit: 10 });
  assert.equal(results.length, 2);
  assert.equal(excluded.no_coordinates, 0);
  assert.ok(results.find((r) => r.id === "nocoord"));
});

test("limit applied after sorting; default 10", () => {
  const venues = Array.from({ length: 15 }, (_, i) => venue({ id: `v${String(i).padStart(2, "0")}`, lat: 52.5 + i * 0.001, lon: 13.4 }));
  const { results } = searchVenues(venues, { queryPoint: BERLIN });
  assert.equal(results.length, 10);
  const r3 = searchVenues(venues, { queryPoint: BERLIN, limit: 3 });
  assert.equal(r3.results.length, 3);
});

test("date range does not filter; date_constraint_applied=false; EXAM_DATES_NOT_IN_SOURCE", () => {
  const venues = [venue({ id: "a", lat: 52.5, lon: 13.4 }), venue({ id: "b", lat: null, lon: null })];
  const noDates = searchVenues(venues, { queryPoint: BERLIN, limit: 10 });
  const withDates = searchVenues(venues, { queryPoint: BERLIN, limit: 10, fromDate: "2027-01-01", toDate: "2027-01-31" });
  assert.equal(withDates.results.length, noDates.results.length, "no date filtering");
  assert.equal(withDates.date_constraint_applied, false);
  assert.ok(withDates.warnings.includes("EXAM_DATES_NOT_IN_SOURCE"));
  assert.equal(withDates.results[0].date_fit, "unknown");
  assert.equal(noDates.results[0].date_fit, "unknown", "unknown without dates too");
});

test("official_registration_url only when confirmed; never invented; null otherwise", () => {
  const { results } = searchVenues([venue()], { queryPoint: BERLIN, limit: 1 });
  assert.equal(results[0].official_registration_url, null);
  assert.equal(results[0].provider_url, null);
  assert.ok(results[0].source_url.includes(".xlsx"));
  assert.equal(results[0].source_document_date, "2026-09-11");
  assert.equal(results[0].source_retrieved_at, "2026-11-28");
});

// ------------------------- verified online registration + payment -------------------------

const ALPHA_ID = "ni-alpha-zentrum-e-v-37081-jonaplatz-6";
const ALPHA_QUOTE_REG = "Eine Online-Anmeldung ist jederzeit über unser Online-Formular möglich";
const ALPHA_QUOTE_PAY = "Bei der Online-Anmeldung zahlen Sie Prüfungsgebühr ebenfalls online";
const ALPHA_URL = "https://www.alpha-zentrum.de/pr%C3%BCfungen/einb%C3%BCrgerungstest/anmeldung/";

function verifiedVenue(over = {}) {
  return venue({
    id: ALPHA_ID, name_de: "Alpha-Zentrum e.V.", operator_name: "Alpha-Zentrum e.V.",
    state_code: "NI", city: "Göttingen", postal_code: "37081",
    street_address: "Jonaplatz 6", full_address: "Jonaplatz 6, 37081 Göttingen",
    lat: 51.5272239, lon: 9.8999625,
    official_registration_url: ALPHA_URL,
    registration_url: ALPHA_URL,
    official_registration_url_evidence: {
      url: ALPHA_URL, quotes: [ALPHA_QUOTE_REG, ALPHA_QUOTE_PAY], verified_at: "2026-11-28",
      why_url_belongs: "Alpha-Zentrum Göttingen EBT Anmeldung page.",
    },
    online_registration_payment: {
      status: "verified",
      registration_evidence_url: ALPHA_URL, payment_evidence_url: ALPHA_URL,
      registration_quotes: [ALPHA_QUOTE_REG], payment_quotes: [ALPHA_QUOTE_PAY],
      verified_at: "2026-11-28", why_url_belongs: "Only this venue_id.",
    },
    ...over,
  });
}

test("filter online_registration_payment=verified keeps only verified, before sort+limit", () => {
  const unknownNear = venue({ id: "zz-unknown-near", lat: 52.52, lon: 13.405 });
  const verifiedFar = verifiedVenue({ lat: 48.1, lon: 11.5 });
  const verifiedNear = verifiedVenue({ id: "aa-verified-near", lat: 52.6, lon: 13.5 });
  const out = searchVenues([unknownNear, verifiedFar, verifiedNear], {
    queryPoint: BERLIN, limit: 1, onlineRegistrationPayment: "verified",
  });
  assert.deepEqual(out.results.map((r) => r.id), ["aa-verified-near"]);
  assert.equal(out.results.length, 1, "limit applies AFTER the verified filter");
  assert.equal(out.excluded.not_online_registration_payment, 1, "unknown excluded");
  assert.ok(out.warnings.includes("ONLINE_REGISTRATION_PAYMENT_FILTER_APPLIED"));
});

test("filtered results carry status, evidence URLs, verbatim quotes and verification date", () => {
  const { results } = searchVenues([verifiedVenue()], {
    queryPoint: BERLIN, limit: 10, onlineRegistrationPayment: "verified",
  });
  const r = results[0];
  assert.equal(r.online_registration_payment, "verified");
  assert.equal(r.official_registration_url, ALPHA_URL);
  assert.equal(r.registration_evidence_url, ALPHA_URL);
  assert.equal(r.payment_evidence_url, ALPHA_URL);
  assert.deepEqual(r.registration_quotes, [ALPHA_QUOTE_REG]);
  assert.deepEqual(r.payment_quotes, [ALPHA_QUOTE_PAY]);
  assert.equal(r.online_registration_payment_verified_at, "2026-11-28");
});

test("unfiltered unknown is reported unknown, never as unsupported, and not mixed into verified", () => {
  const unknown = venue({ id: "unknown-1" });
  const all = searchVenues([unknown, verifiedVenue()], { queryPoint: BERLIN, limit: 10 });
  assert.equal(all.results.length, 2);
  assert.equal(all.results.find((r) => r.id === "unknown-1").online_registration_payment, "unknown");
  assert.equal(all.results.find((r) => r.id === "unknown-1").official_registration_url, null);
  const verifiedOnly = searchVenues([unknown, verifiedVenue()], {
    queryPoint: BERLIN, limit: 10, onlineRegistrationPayment: "verified",
  });
  assert.deepEqual(verifiedOnly.results.map((r) => r.id), [ALPHA_ID]);
});

test("online_registration_payment parameter only accepts 'verified'; empty/unknown -> 400", () => {
  const base = "postal_code=10781&";
  assert.equal(parseSearchParams(new URLSearchParams(base)).params.online_registration_payment, null);
  const ok = parseSearchParams(new URLSearchParams(base + "online_registration_payment=verified"));
  assert.ok(ok.ok);
  assert.equal(ok.params.online_registration_payment, "verified");
  for (const bad of ["", "unknown", "yes", "true", "Verified"]) {
    const r = parseSearchParams(new URLSearchParams(base + `online_registration_payment=${bad}`));
    assert.ok(!r.ok, bad);
    assert.equal(r.status, 400);
  }
});

// ------------------------- parameter validation -------------------------

test("exactly one location required: address | postal_code | lat+lon", () => {
  assert.ok(parseSearchParams(new URLSearchParams("")).error);
  assert.ok(parseSearchParams(new URLSearchParams("postal_code=10781&lat=52.5&lon=13.4")).error);
  assert.ok(parseSearchParams(new URLSearchParams("address=Berlin&postal_code=10781")).error);
  assert.ok(parseSearchParams(new URLSearchParams("lat=52.5")).error, "lat without lon");
  assert.ok(parseSearchParams(new URLSearchParams("lon=13.4")).error, "lon without lat");
  assert.ok(parseSearchParams(new URLSearchParams("postal_code=10781&lat=52.5")).error);
  assert.equal(parseSearchParams(new URLSearchParams("postal_code=10781")).ok, true);
  assert.equal(parseSearchParams(new URLSearchParams("address=Berlin")).ok, true);
  assert.equal(parseSearchParams(new URLSearchParams("lat=52.5&lon=13.4")).ok, true);
});

test("invalid postal -> 400; German 5-digit only; leading zeros kept", () => {
  for (const bad of ["1234", "123456", "abcde", "10a81", "", "1078"]) {
    const r = parseSearchParams(new URLSearchParams(`postal_code=${bad}`));
    assert.ok(!r.ok, `postal_code=${bad}`);
    assert.equal(r.status, 400);
  }
  const r = parseSearchParams(new URLSearchParams("postal_code=03130"));
  assert.ok(r.ok);
  assert.equal(r.params.postal_code, "03130");
});

test("invalid coordinates -> 400", () => {
  for (const q of ["lat=abc&lon=13.4", "lat=52.5&lon=abc", "lat=91&lon=13.4", "lat=52.5&lon=181", "lat=-91&lon=13.4", "lat=52.5&lon=-181", "lat=NaN&lon=13.4", "lat=52.5&lon=Infinity", "lat=&lon=13.4"]) {
    const r = parseSearchParams(new URLSearchParams(q));
    assert.ok(!r.ok, q);
    assert.equal(r.status, 400);
  }
});

test("coordinates outside Germany -> 400", () => {
  const r = parseSearchParams(new URLSearchParams("lat=40.7128&lon=-74.006"));
  assert.ok(!r.ok);
  assert.equal(r.status, 400);
  const ok = parseSearchParams(new URLSearchParams("lat=52.52&lon=13.405"));
  assert.ok(ok.ok);
});

test("from_date/to_date must be paired, ISO 8601, real calendar dates, from<=to", () => {
  const base = "postal_code=10781&";
  assert.ok(!parseSearchParams(new URLSearchParams(base + "from_date=2027-01-01")).ok, "from without to");
  assert.ok(!parseSearchParams(new URLSearchParams(base + "to_date=2027-01-31")).ok, "to without from");
  assert.ok(!parseSearchParams(new URLSearchParams(base + "from_date=2027-1-1&to_date=2027-01-31")).ok, "needs YYYY-MM-DD");
  assert.ok(!parseSearchParams(new URLSearchParams(base + "from_date=2027-02-30&to_date=2027-03-01")).ok, "not a real date");
  assert.ok(!parseSearchParams(new URLSearchParams(base + "from_date=2027-13-01&to_date=2027-13-02")).ok, "month 13");
  assert.ok(!parseSearchParams(new URLSearchParams(base + "from_date=not-a-date&to_date=2027-01-31")).ok);
  assert.ok(!parseSearchParams(new URLSearchParams(base + "from_date=2027-02-01&to_date=2027-01-01")).ok, "from>to");
  const ok = parseSearchParams(new URLSearchParams(base + "from_date=2027-01-01&to_date=2027-01-31"));
  assert.ok(ok.ok, JSON.stringify(ok));
  assert.equal(ok.params.from_date, "2027-01-01");
});

test("max_distance_km positive number; invalid -> 400; default unlimited", () => {
  const base = "postal_code=10781&";
  for (const bad of ["0", "-5", "abc", "Infinity", "NaN", ""]) {
    assert.ok(!parseSearchParams(new URLSearchParams(base + `max_distance_km=${bad}`)).ok, bad);
  }
  const ok = parseSearchParams(new URLSearchParams(base + "max_distance_km=12.5"));
  assert.ok(ok.ok);
  assert.equal(ok.params.max_distance_km, 12.5);
  assert.equal(parseSearchParams(new URLSearchParams(base)).params.max_distance_km, null);
});

test("limit integer 1-50 default 10; invalid -> 400", () => {
  const base = "postal_code=10781&";
  assert.equal(parseSearchParams(new URLSearchParams(base)).params.limit, 10);
  assert.ok(parseSearchParams(new URLSearchParams(base + "limit=1")).ok);
  assert.ok(parseSearchParams(new URLSearchParams(base + "limit=50")).ok);
  for (const bad of ["0", "51", "-1", "2.5", "abc", ""]) {
    assert.ok(!parseSearchParams(new URLSearchParams(base + `limit=${bad}`)).ok, bad);
  }
});

// ------------------------- location resolution -------------------------

test("resolveLocation: lat+lon passthrough; repo caches for postal + city; 409 ambiguous; 422 failure", async () => {
  const geocoder = {
    async resolvePostal(plz) { return plz === "10781" ? { lat: 52.49, lon: 13.35, display: plz } : null; },
    async resolveAddress(q) {
      if (q.toLowerCase() === "berlin") return { lat: 52.52, lon: 13.405, display: "Berlin", candidates: [{ lat: 52.52, lon: 13.405, display: "Berlin" }] };
      if (q.toLowerCase() === "frankfurt") return { ambiguous: true, candidates: [{ display: "Frankfurt am Main", lat: 50.11, lon: 8.68 }, { display: "Frankfurt (Oder)", lat: 52.34, lon: 14.55 }] };
      return null;
    },
  };
  assert.deepEqual((await resolveLocation({ kind: "latlon", lat: 1, lon: 2 }, geocoder)).point, { lat: 1, lon: 2 });
  const plz = await resolveLocation({ kind: "postal_code", postal_code: "10781" }, geocoder);
  assert.ok(plz.ok);
  const city = await resolveLocation({ kind: "address", address: "Berlin" }, geocoder);
  assert.ok(city.ok);
  const amb = await resolveLocation({ kind: "address", address: "Frankfurt" }, geocoder);
  assert.equal(amb.ambiguous, true);
  assert.equal(amb.candidates.length, 2);
  const fail = await resolveLocation({ kind: "address", address: "zzz nowhere" }, geocoder);
  assert.equal(fail.ok, false);
});
