import { test } from "node:test";
import assert from "node:assert/strict";
import { resolveQuery, sortVenues, haversineKm, slug, type GeoCaches, type VenueLite } from "./geocode.ts";

const caches: GeoCaches = {
  postal: { "10781": { lat: 52.49, lon: 13.35, n: 1 }, "03130": { lat: 51.79, lon: 14.14, n: 1 } },
  city: {
    berlin: { name: "Berlin", lat: 52.52, lon: 13.405, n: 1 },
    "frankfurt-am-main": { name: "Frankfurt am Main", lat: 50.11, lon: 8.68, n: 1 },
    "frankfurt-oder": { name: "Frankfurt (Oder)", lat: 52.34, lon: 14.55, n: 1 },
  },
};

const venues: VenueLite[] = [
  { id: "v1", name_de: "VHS Berlin", city: "Berlin", postal_code: "10781", lat: 52.49, lon: 13.35, full_address: "x", state_code: "BE" },
];

test("empty input -> kind empty", async () => {
  assert.equal((await resolveQuery("   ", { caches, venues })).kind, "empty");
  assert.equal((await resolveQuery("", { caches, venues })).kind, "empty");
});

test("5-digit postal resolves via cache; leading zeros kept", async () => {
  const r = await resolveQuery("03130", { caches, venues });
  assert.equal(r.kind, "ok");
  if (r.kind === "ok") { assert.equal(r.via, "postal_code"); assert.ok(r.point); }
  const r2 = await resolveQuery("10781", { caches, venues });
  assert.equal(r2.kind, "ok");
});

test("city name resolves", async () => {
  const r = await resolveQuery("Berlin", { caches, venues });
  assert.equal(r.kind, "ok");
  if (r.kind === "ok") assert.equal(r.display, "Berlin");
});

test("ambiguous city -> candidates", async () => {
  const r = await resolveQuery("Frankfurt", { caches, venues });
  assert.equal(r.kind, "ambiguous");
  if (r.kind === "ambiguous") assert.ok(r.candidates.length >= 2);
});

test("unknown -> not_found", async () => {
  const r = await resolveQuery("zzzzz nowhere", { caches, venues });
  assert.equal(r.kind, "not_found");
});

// A street-containing address must NOT silently become a bare postal-code
// centroid. It must be street-geocoded + street-name verified, or be
// ambiguous/unverified. These two must NOT return the same verified-street point.
test("street address is NOT resolved to bare postal centroid (Barbarossaplatz 5 vs Wrong Street 999)", async () => {
  const a = await resolveQuery("Barbarossaplatz 5", { caches, venues, allowNetwork: false });
  const b = await resolveQuery("Wrong Street 999, 10781 Berlin", { caches, venues, allowNetwork: false });
  // Barbarossaplatz 5 here has no venue match in `venues` + offline -> not a postal centroid
  const samePoint = a.kind === "ok" && b.kind === "ok" && a.point && b.point &&
    a.point.lat === b.point.lat && a.point.lon === b.point.lon;
  assert.ok(!samePoint, "must not return same verified-street coordinate");
  // fabricated street must not be "ok verified postal centroid"
  assert.ok(!(b.kind === "ok" && b.via === "postal_code"), "Wrong Street must not become postal centroid");
  assert.ok(b.kind === "unverified" || b.kind === "ambiguous" || b.kind === "not_found", `got ${b.kind}`);
});

test("full address with postal + street is street-verified, not bare postal centroid", async () => {
  // offline: nothing to verify street against in `caches`, no venue -> unverified/not postal
  const r = await resolveQuery("Barbarossaplatz 5, 10781 Berlin", { caches, venues: [], allowNetwork: false });
  assert.ok(!(r.kind === "ok" && r.via === "postal_code"), "not silently postal centroid");
  assert.ok(r.kind === "unverified" || r.kind === "ambiguous" || r.kind === "not_found" || r.kind === "ok");
  // if ok, must be verified street, NOT via postal_code
  if (r.kind === "ok") assert.notEqual(r.via, "postal_code");
});

test("pure 5-digit postal still uses postal centroid", async () => {
  const r = await resolveQuery("10781", { caches, venues });
  assert.equal(r.kind, "ok");
  if (r.kind === "ok") assert.equal(r.via, "postal_code");
});

test("slug transliterates German umlauts", () => {
  assert.equal(slug("München"), "muenchen");
  assert.equal(slug("Frankfurt (Oder)"), "frankfurt-oder");
  assert.equal(slug("Köln"), "koeln");
});

test("haversine symmetric; 0 for same point", () => {
  assert.equal(haversineKm(52.5, 13.4, 52.5, 13.4), 0);
  assert.ok(Math.abs(haversineKm(52.5, 13.4, 48.1, 11.5) - haversineKm(48.1, 11.5, 52.5, 13.4)) < 1e-9);
});

test("sortVenues distance asc, no-coord last, stable id; name mode", () => {
  const v = [
    { id: "b", name_de: "B", lat: null, lon: null },
    { id: "a", name_de: "A", lat: 52.5, lon: 13.4 },
  ];
  const d = sortVenues(v, { lat: 52.5, lon: 13.4 }, "distance");
  assert.equal(d[0].id, "a"); assert.equal(d[1].id, "b"); assert.equal(d[1].distanceKm, null);
  const n = sortVenues(v, null, "name");
  assert.deepEqual(n.map((x) => x.id), ["a", "b"]);
});

// Online simulation: SAME coordinates-only Nominatim response (no name fields, no
// road/street name) for BOTH queries. Missing street name -> unverified; user
// input must NOT be used to fill result name and pass street verification.
test("coords-only Nominatim response (no name/road) => unverified, not same verified street", async () => {
  const coordsOnlyFetch = (async () => ({ ok: true, json: async () => [{ lat: "52.4922983", lon: "13.3498081" }] })) as unknown as typeof fetch;
  const emptyCaches = { postal: {}, city: {} };
  const a = await resolveQuery("Barbarossaplatz 5", { caches: emptyCaches, venues: [], allowNetwork: true, fetchImpl: coordsOnlyFetch });
  const b = await resolveQuery("Wrong Street 999, 10781 Berlin", { caches: emptyCaches, venues: [], allowNetwork: true, fetchImpl: coordsOnlyFetch });
  for (const r of [a, b]) {
    assert.ok(!(r.kind === "ok" && r.verifiedStreet === true), `${r.kind} must not be verifiedStreet`);
    assert.ok(r.kind !== "ok" || r.via !== "address", "coords-only must not verify street");
  }
  const same = a.kind === "ok" && b.kind === "ok" && a.point && b.point && a.point.lat === b.point.lat && a.point.lon === b.point.lon;
  assert.ok(!same, "must not return same verified-street coordinate");
  assert.ok(b.kind === "unverified" || b.kind === "ambiguous" || b.kind === "not_found", `got ${b.kind}`);
  // user input not used to fill result name to pass verification
  assert.ok(!(b.kind === "ok" && b.verifiedStreet), "no fabricated result name");
});

test("result without street name is unverified even if display_name present", async () => {
  const namedNoStreet = (async () => ({ ok: true, json: async () => [{ lat: "52.4922983", lon: "13.3498081", display_name: "Some Place, Berlin" }] })) as unknown as typeof fetch;
  const r = await resolveQuery("Wrong Street 999, 10781 Berlin", { caches: { postal: {}, city: {} }, venues: [], allowNetwork: true, fetchImpl: namedNoStreet });
  assert.ok(!(r.kind === "ok" && r.verifiedStreet === true));
});
