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

test("postal embedded in full address still locates", async () => {
  const r = await resolveQuery("Barbarossaplatz 5, 10781 Berlin", { caches, venues });
  assert.equal(r.kind, "ok");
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
