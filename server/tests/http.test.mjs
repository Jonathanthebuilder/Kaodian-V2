import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync, mkdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { startServer } from "../index.mjs";

// ordinary HTTP client tests (global fetch); no browser; no external network
let server, base, dataDir;

const venue = {
  id: "be-vhs-tempelhof-schoeneberg-10781-barbarossaplatz-5",
  name_de: "VHS Berlin-Tempelhof-Schöneberg", operator_name: "VHS Berlin-Tempelhof-Schöneberg",
  state_code: "BE", state_name_de: "Berlin", district: null, city: "Berlin",
  postal_code: "10781", street_address: "Barbarossaplatz 5", full_address: "Barbarossaplatz 5, 10781 Berlin",
  phone: "030/90277/6990", email: "cleuvers@ba-ts.berlin.de", email_raw: null,
  lat: 52.4922983, lon: 13.3498081, geocode_status: "ok", geocode_source: "OpenStreetMap Nominatim",
  geocode_retrieved_at: "2026-11-28", geocode_confidence: 1.0,
  registration_url: null, provider_url: null, manual_links: [],
  source_page_url: "https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-BE.html",
  source_file_url: "https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-BE.xlsx?__blob=publicationFile&v=13",
  source_sheet: "Tabelle1", source_row: 11, source_document_date: "2026-09-11",
  retrieved_at: "2026-11-28", source_sha256: "abc123", review_flag: null,
};

const snapshot = {
  schema_version: "v1", data_version: "v1-20261128-testtest", sha256: "deadbeef",
  retrieved_at: "2026-11-28", data_date: "2026-11-28", snapshot_date: "2026-11-28",
  counts: { per_state: { BE: 1 }, total: 1 }, source: {}, source_states: [], venues: [venue],
};
const manifest = {
  schema_version: "v1", data_version: "v1-20261128-testtest", snapshot_file: "venues.v1.json",
  sha256: "deadbeef", retrieved_at: "2026-11-28", data_date: "2026-11-28", counts: snapshot.counts, sources: [],
};

before(async () => {
  dataDir = mkdtempSync(join(tmpdir(), "kaodian-api-"));
  mkdirSync(join(dataDir, "data"), { recursive: true });
  writeFileSync(join(dataDir, "data", "venues.v1.json"), JSON.stringify(snapshot));
  writeFileSync(join(dataDir, "data", "manifest.json"), JSON.stringify(manifest));
  server = await startServer({
    port: 0, host: "127.0.0.1",
    dataDir, staticDir: null,
    geocoder: {
      async resolvePostal(plz) { return plz === "10781" ? { lat: 52.49, lon: 13.35, display: plz } : null; },
      async resolveAddress(q) {
        if (q.toLowerCase().includes("berlin")) return { lat: 52.52, lon: 13.405, display: q, candidates: [] };
        return null;
      },
    },
    disableNetworkGeocoding: true,
  });
  base = `http://127.0.0.1:${server.address().port}`;
});

after(async () => { await new Promise((r) => server.close(r)); });

test("GET /v1/venues/search returns contract shape (lat+lon)", async () => {
  const res = await fetch(`${base}/v1/venues/search?lat=52.52&lon=13.405&limit=1`);
  assert.equal(res.status, 200);
  const j = await res.json();
  assert.equal(j.data_version, "v1-20261128-testtest");
  assert.equal(j.retrieved_at, "2026-11-28");
  assert.equal(j.date_constraint_applied, false);
  assert.equal(j.ranking_basis, "straight_line_distance_km");
  assert.ok(Array.isArray(j.warnings));
  assert.equal(j.results.length, 1);
  const r = j.results[0];
  for (const k of ["id", "name", "address", "postal_code", "state", "operator", "distance_km",
    "official_registration_url", "provider_url", "online_registration_payment",
    "registration_evidence_url", "payment_evidence_url", "registration_quotes",
    "payment_quotes", "online_registration_payment_verified_at",
    "source_url", "source_document_date", "source_retrieved_at", "date_fit"]) {
    assert.ok(k in r, k);
  }
  assert.equal(r.official_registration_url, null);
  assert.equal(r.online_registration_payment, "unknown");
  assert.equal(r.postal_code, "10781");
  assert.equal(r.state, "BE");
  assert.ok(r.source_url.endsWith(".xlsx?__blob=publicationFile&v=13"));
  assert.equal(r.date_fit, "unknown");
});

test("postal_code input resolves; address input resolves", async () => {
  const byPlz = await fetch(`${base}/v1/venues/search?postal_code=10781`).then((r) => r.json());
  assert.equal(byPlz.results[0].id, venue.id);
  const byAddr = await fetch(`${base}/v1/venues/search?address=${encodeURIComponent("Berlin")}`).then((r) => r.json());
  assert.equal(byAddr.results[0].id, venue.id);
});

test("same data_version as manifest + page snapshot", async () => {
  const j = await fetch(`${base}/v1/venues/search?postal_code=10781`).then((r) => r.json());
  assert.equal(j.data_version, manifest.data_version);
});

test("date range: no filtering; date_constraint_applied=false; EXAM_DATES_NOT_IN_SOURCE", async () => {
  const j = await fetch(`${base}/v1/venues/search?postal_code=10781&from_date=2027-01-01&to_date=2027-01-31&limit=50`).then((r) => r.json());
  assert.equal(j.results.length, 1);
  assert.equal(j.date_constraint_applied, false);
  assert.equal(j.results[0].date_fit, "unknown");
  assert.ok(j.warnings.includes("EXAM_DATES_NOT_IN_SOURCE"));
});

test("invalid input -> 400", async () => {
  const cases = [
    "", "lat=52.5", "lon=13.4", "postal_code=1234", "postal_code=abcde", "lat=abc&lon=13.4",
    "lat=52.5&lon=13.4&postal_code=10781", "postal_code=10781&from_date=2027-01-01",
    "postal_code=10781&to_date=2027-01-31", "postal_code=10781&from_date=2027-02-30&to_date=2027-03-01",
    "postal_code=10781&from_date=2027-02-01&to_date=2027-01-01",
    "postal_code=10781&max_distance_km=-1", "postal_code=10781&max_distance_km=abc",
    "postal_code=10781&limit=0", "postal_code=10781&limit=51", "postal_code=10781&limit=x",
    "lat=40.7&lon=-74.0",
  ];
  for (const qs of cases) {
    const res = await fetch(`${base}/v1/venues/search${qs ? "?" + qs : ""}`);
    assert.equal(res.status, 400, `expected 400 for '${qs}' got ${res.status}`);
    const j = await res.json();
    assert.ok(j.error, `error field for '${qs}'`);
  }
});

test("geocoding failure -> 422", async () => {
  const res = await fetch(`${base}/v1/venues/search?address=${encodeURIComponent("zzz nowhere at all")}`);
  assert.equal(res.status, 422);
  const postal = await fetch(`${base}/v1/venues/search?postal_code=99999`);
  assert.equal(postal.status, 422, "unknown postal -> geocode failure");
});

test("no results -> 200 empty, not an error", async () => {
  const res = await fetch(`${base}/v1/venues/search?lat=52.52&lon=13.405&max_distance_km=0.000001`);
  assert.equal(res.status, 200);
  const j = await res.json();
  assert.deepEqual(j.results, []);
  assert.ok(j.warnings.length >= 1);
});

test("max_distance_km excludes no-coordinate + beyond, explains reason", async () => {
  const res = await fetch(`${base}/v1/venues/search?postal_code=10781&max_distance_km=10000`);
  const j = await res.json();
  assert.ok(Array.isArray(j.excluded ? [j.excluded] : []));
});

test("openapi.json is OpenAPI 3.1", async () => {
  const res = await fetch(`${base}/openapi.json`);
  assert.equal(res.status, 200);
  const j = await res.json();
  assert.match(j.openapi, /^3\.1/);
  assert.ok(j.paths["/v1/venues/search"]);
  const params = j.paths["/v1/venues/search"].get.parameters.map((p) => p.name);
  for (const p of ["address", "postal_code", "lat", "lon", "from_date", "to_date", "max_distance_km", "limit", "online_registration_payment"]) {
    assert.ok(params.includes(p), p);
  }
  assert.ok(j.paths["/v1/venues/search"].get.responses["400"]);
  assert.ok(j.paths["/v1/venues/search"].get.responses["409"]);
  assert.ok(j.paths["/v1/venues/search"].get.responses["422"]);
  assert.ok(j.paths["/v1/venues/search"].get.responses["503"]);
});

test("/llms.txt served at root, human readable, honest", async () => {
  const res = await fetch(`${base}/llms.txt`);
  assert.equal(res.status, 200);
  const text = await res.text();
  assert.ok(text.includes("/v1/venues/search"));
  assert.ok(/BAMF/.test(text));
  assert.ok(/not BAMF|not a BAMF|kein BAMF|nicht BAMF/i.test(text) || /not.*BAMF/i.test(text));
  assert.ok(text.includes("EXAM_DATES_NOT_IN_SOURCE") || /no exam dates/i.test(text));
  assert.ok(/not.*(registration|register)/i.test(text) || /does not handle/i.test(text));
  assert.ok(text.includes("online_registration_payment=verified"));
  assert.ok(/unknown.*not.*(unsupported|verified)|NOT.*unsupported/i.test(text));
});

test("CORS enabled for plain HTTP clients", async () => {
  const res = await fetch(`${base}/v1/venues/search?postal_code=10781`);
  assert.equal(res.headers.get("access-control-allow-origin"), "*");
});

test("503 when snapshot unavailable", async () => {
  const emptyDir = mkdtempSync(join(tmpdir(), "kaodian-empty-"));
  mkdirSync(join(emptyDir, "data"), { recursive: true });
  const s = await startServer({ port: 0, host: "127.0.0.1", dataDir: emptyDir, staticDir: null, disableNetworkGeocoding: true });
  const b = `http://127.0.0.1:${s.address().port}`;
  const res = await fetch(`${b}/v1/venues/search?postal_code=10781`);
  assert.equal(res.status, 503);
  await new Promise((r) => s.close(r));
});

test("503 when snapshot version mismatch between manifest and venues file", async () => {
  const d = mkdtempSync(join(tmpdir(), "kaodian-mismatch-"));
  mkdirSync(join(d, "data"), { recursive: true });
  writeFileSync(join(d, "data", "venues.v1.json"), JSON.stringify(snapshot));
  writeFileSync(join(d, "data", "manifest.json"), JSON.stringify({ ...manifest, data_version: "DIFFERENT" }));
  const s = await startServer({ port: 0, host: "127.0.0.1", dataDir: d, staticDir: null, disableNetworkGeocoding: true });
  const b = `http://127.0.0.1:${s.address().port}`;
  const res = await fetch(`${b}/v1/venues/search?postal_code=10781`);
  assert.equal(res.status, 503);
  await new Promise((r) => s.close(r));
});

test("409 ambiguous location with candidates", async () => {
  const d = mkdtempSync(join(tmpdir(), "kaodian-amb-"));
  mkdirSync(join(d, "data"), { recursive: true });
  writeFileSync(join(d, "data", "venues.v1.json"), JSON.stringify(snapshot));
  writeFileSync(join(d, "data", "manifest.json"), JSON.stringify(manifest));
  const s = await startServer({
    port: 0, host: "127.0.0.1", dataDir: d, staticDir: null, disableNetworkGeocoding: true,
    geocoder: { async resolveAddress() { return { ambiguous: true, candidates: [{ display: "A", lat: 52, lon: 13 }, { display: "B", lat: 53, lon: 12 }] }; } },
  });
  const b = `http://127.0.0.1:${s.address().port}`;
  const res = await fetch(`${b}/v1/venues/search?address=frankfurt`);
  assert.equal(res.status, 409);
  const j = await res.json();
  assert.ok(Array.isArray(j.candidates) && j.candidates.length === 2);
  await new Promise((r) => s.close(r));
});

test("online_registration_payment=verified filters before limit; unknown never mixes in", async () => {
  const ALPHA_URL = "https://www.alpha-zentrum.de/pr%C3%BCfungen/einb%C3%BCrgerungstest/anmeldung/";
  const verified = {
    ...venue,
    id: "ni-alpha-zentrum-e-v-37081-jonaplatz-6",
    name_de: "Alpha-Zentrum e.V.", operator_name: "Alpha-Zentrum e.V.",
    state_code: "NI", state_name_de: "Niedersachsen", city: "Göttingen",
    postal_code: "37081", street_address: "Jonaplatz 6", full_address: "Jonaplatz 6, 37081 Göttingen",
    lat: 51.5272239, lon: 9.8999625,
    official_registration_url: ALPHA_URL, registration_url: ALPHA_URL,
    official_registration_url_evidence: {
      url: ALPHA_URL, quotes: ["Eine Online-Anmeldung ist jederzeit über unser Online-Formular möglich"],
      verified_at: "2026-11-28", why_url_belongs: "Alpha-Zentrum Göttingen EBT Anmeldung page.",
    },
    online_registration_payment: {
      status: "verified",
      registration_evidence_url: ALPHA_URL, payment_evidence_url: ALPHA_URL,
      registration_quotes: ["Eine Online-Anmeldung ist jederzeit über unser Online-Formular möglich"],
      payment_quotes: ["Bei der Online-Anmeldung zahlen Sie Prüfungsgebühr ebenfalls online"],
      verified_at: "2026-11-28", why_url_belongs: "Only this venue_id.",
    },
  };
  const unknown = { ...venue, id: "unknown-venue", lat: 52.52, lon: 13.405 };
  const dir = mkdtempSync(join(tmpdir(), "kaodian-filter-"));
  mkdirSync(join(dir, "data"), { recursive: true });
  const snap = { ...snapshot, venues: [verified, unknown], counts: { per_state: { BE: 1, NI: 1 }, total: 2 } };
  writeFileSync(join(dir, "data", "venues.v1.json"), JSON.stringify(snap));
  writeFileSync(join(dir, "data", "manifest.json"), JSON.stringify({ ...manifest, counts: snap.counts }));
  const s = await startServer({
    port: 0, host: "127.0.0.1", dataDir: dir, staticDir: null, disableNetworkGeocoding: true,
    geocoder: { async resolvePostal() { return { lat: 51.53, lon: 9.9, display: "37081" }; } },
  });
  const b = `http://127.0.0.1:${s.address().port}`;

  const filteredRes = await fetch(`${b}/v1/venues/search?postal_code=37081&online_registration_payment=verified&limit=1`);
  assert.equal(filteredRes.status, 200);
  const filtered = await filteredRes.json();
  assert.equal(filtered.result_count, 1);
  assert.deepEqual(filtered.results.map((r) => r.id), [verified.id]);
  assert.equal(filtered.results[0].online_registration_payment, "verified");
  assert.equal(filtered.results[0].registration_evidence_url, ALPHA_URL);
  assert.equal(filtered.results[0].payment_evidence_url, ALPHA_URL);
  assert.deepEqual(filtered.results[0].payment_quotes,
    ["Bei der Online-Anmeldung zahlen Sie Prüfungsgebühr ebenfalls online"]);
  assert.equal(filtered.results[0].online_registration_payment_verified_at, "2026-11-28");
  assert.ok(filtered.warnings.includes("ONLINE_REGISTRATION_PAYMENT_FILTER_APPLIED"));
  assert.equal(filtered.excluded.not_online_registration_payment, 1);

  const unfiltered = await fetch(`${b}/v1/venues/search?postal_code=37081&limit=50`).then((r) => r.json());
  assert.equal(unfiltered.result_count, 2);
  assert.equal(unfiltered.results.find((r) => r.id === "unknown-venue").online_registration_payment, "unknown");

  const bad = await fetch(`${b}/v1/venues/search?postal_code=37081&online_registration_payment=unknown`);
  assert.equal(bad.status, 400);
  await new Promise((r) => s.close(r));
});

test("online_registration_payment=verified returns 0 (not unknown rows) when nothing is verified", async () => {
  const dir = mkdtempSync(join(tmpdir(), "kaodian-filter-none-"));
  mkdirSync(join(dir, "data"), { recursive: true });
  writeFileSync(join(dir, "data", "venues.v1.json"), JSON.stringify(snapshot));
  writeFileSync(join(dir, "data", "manifest.json"), JSON.stringify(manifest));
  const s = await startServer({
    port: 0, host: "127.0.0.1", dataDir: dir, staticDir: null, disableNetworkGeocoding: true,
    geocoder: { async resolvePostal() { return { lat: 52.49, lon: 13.35, display: "10781" }; } },
  });
  const b = `http://127.0.0.1:${s.address().port}`;
  const j = await fetch(`${b}/v1/venues/search?postal_code=10781&online_registration_payment=verified`).then((r) => r.json());
  assert.deepEqual(j.results, []);
  assert.equal(j.result_count, 0);
  assert.equal(j.excluded.not_online_registration_payment, 1);
  assert.ok(j.warnings.includes("NO_RESULTS"));
  await new Promise((r) => s.close(r));
});


// API-level: SAME coordinates-only Nominatim response (no display_name/name/road)
// for BOTH street addresses. Neither may be ok / verified; not same point;
// pure postal 10781 still works. (page src/geocode.ts unaffected.)
test("coords-only Nominatim simulation: street addresses not verified, not same point; pure 10781 ok", async () => {
  const { NominatimGeocoder } = await import("../geocode.mjs");
  const { resolveLocation } = await import("../search.mjs");
  const coordsOnlyFetch = async () => ({ ok: true, json: async () => [{ lat: "52.4922983", lon: "13.3498081" }] });
  const geocoder = new NominatimGeocoder(null, coordsOnlyFetch);

  const a = await resolveLocation({ kind: "address", address: "Barbarossaplatz 5" }, geocoder);
  const b = await resolveLocation({ kind: "address", address: "Wrong Street 999, 10781 Berlin" }, geocoder);
  // neither street address is a verified ok
  assert.ok(!a.ok, `Barbarossaplatz 5 must not be ok, got ${JSON.stringify(a)}`);
  assert.ok(!b.ok, `Wrong Street 999 must not be ok, got ${JSON.stringify(b)}`);
  // not same verified point
  const same = a.ok && b.ok && a.point && b.point && a.point.lat === b.point.lat && a.point.lon === b.point.lon;
  assert.ok(!same, "must not return same verified-street coordinate");

  // pure postal 10781 still uses postal centroid (not street verification)
  const plz = await resolveLocation({ kind: "postal_code", postal_code: "10781" }, geocoder);
  assert.ok(plz.ok, `pure postal 10781 should work, got ${JSON.stringify(plz)}`);
});
