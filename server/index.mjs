// Locally runnable HTTPS-style HTTP service for the venue search contract.
//   node server/index.mjs            (HTTP on 127.0.0.1:8787)
//   node server/index.mjs --https    (self-signed TLS on 127.0.0.1:8788, localhost only)
// Reads the SAME approved snapshot as the static page (public/data/venues.v1.json).
// PRODUCTION NOTE: https://api.kaodian.94software.com is NOT live; no DNS; nothing deployed.
import { createServer } from "node:http";
import { createServer as createHttpsServer } from "node:https";
import { readFileSync, existsSync, mkdtempSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { parseSearchParams, resolveLocation, searchVenues, RANKING_BASIS } from "./search.mjs";
import { makeGeocoder, OSM_ATTRIBUTION } from "./geocode.mjs";

const __dirname = dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = join(__dirname, "..");

function readJson(path) {
  return JSON.parse(readFileSync(path, "utf-8"));
}

function loadSnapshot(dataDir) {
  const dataRoot = join(dataDir, "data");
  // readers read ONLY the single atomic pointer (CURRENT.json) to a complete versioned group
  let groupRel; let ptr = null;
  if (existsSync(join(dataRoot, "CURRENT.json"))) {
    ptr = readJson(join(dataRoot, "CURRENT.json"));
    if (!ptr || !ptr.group) throw new Error("invalid CURRENT.json pointer");
    groupRel = ptr.group;
  } else {
    groupRel = "."; // legacy flat layout fallback
  }
  const groupDir = join(dataRoot, groupRel);
  const snap = readJson(join(groupDir, "venues.v1.json"));
  const manifest = readJson(join(groupDir, "manifest.json"));
  if (snap.data_version !== manifest.data_version) {
    throw new Error(`snapshot version mismatch: venues.v1.json=${snap.data_version} manifest=${manifest.data_version}`);
  }
  if (ptr && ptr.data_version && ptr.data_version !== snap.data_version) {
    throw new Error(`pointer data_version ${ptr.data_version} != group ${snap.data_version}`);
  }
  if (snap.schema_version !== "v1" || manifest.schema_version !== "v1") throw new Error("unsupported schema_version");
  return { snap, manifest, dataRoot };
}

function json(res, status, obj) {
  const body = JSON.stringify(obj);
  res.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, OPTIONS",
    "Access-Control-Allow-Headers": "*",
    "Cache-Control": "no-store",
  });
  res.end(body);
}

export async function startServer(opts = {}) {
  const dataDir = opts.dataDir ?? join(REPO_ROOT, "public");
  const staticDir = opts.staticDir === undefined ? join(REPO_ROOT, "public") : opts.staticDir;
  const port = opts.port ?? Number(process.env.PORT ?? 8787);
  const host = opts.host ?? "127.0.0.1";
  const tls = opts.tls ?? null;
  const disableNetworkGeocoding = opts.disableNetworkGeocoding ?? (process.env.GEOCODE_NETWORK === "off");

  let loaded = null;
  let loadError = null;
  try { loaded = loadSnapshot(dataDir); } catch (e) { loadError = e; }

  const venues = loaded?.snap?.venues ?? [];
  const geocoder = opts.geocoder ?? makeGeocoder(loaded?.dataRoot ?? join(dataDir, "data"), venues, { network: !disableNetworkGeocoding });

  const openapiPath = join(__dirname, "openapi.json");
  const llmsPath = existsSync(join(dataDir, "llms.txt")) ? join(dataDir, "llms.txt") : join(__dirname, "llms.txt");

  async function handleSearch(url, res) {
    if (!loaded) {
      return json(res, 503, { error: "SNAPSHOT_UNAVAILABLE", message: `snapshot unavailable: ${loadError?.message ?? "unknown"}` });
    }
    const parsed = parseSearchParams(url.searchParams);
    if (!parsed.ok) return json(res, parsed.status, { error: parsed.error, message: parsed.message });
    const p = parsed.params;

    let loc;
    try {
      loc = await resolveLocation(
        { kind: p.kind, address: p.address, postal_code: p.postal_code, lat: p.lat, lon: p.lon },
        geocoder
      );
    } catch (e) {
      return json(res, 422, { error: "GEOCODE_FAILED", message: `geocoding failed: ${e?.message ?? e}` });
    }
    if (!loc.ok) {
      if (loc.ambiguous) return json(res, 409, { error: "AMBIGUOUS_LOCATION", message: "location is ambiguous; pick a candidate", candidates: loc.candidates });
      return json(res, 422, { error: loc.error ?? "GEOCODE_FAILED", message: loc.message ?? "could not resolve location" });
    }

    const out = searchVenues(venues, {
      queryPoint: loc.point,
      limit: p.limit,
      maxDistanceKm: p.max_distance_km,
      fromDate: p.from_date,
      toDate: p.to_date,
      onlineRegistrationPayment: p.online_registration_payment,
    });

    return json(res, 200, {
      data_version: loaded.snap.data_version,
      retrieved_at: loaded.snap.retrieved_at,
      date_constraint_applied: out.date_constraint_applied,
      ranking_basis: RANKING_BASIS,
      warnings: out.warnings,
      query: {
        kind: p.kind, resolved_point: loc.point, display: loc.display ?? null,
        max_distance_km: p.max_distance_km, limit: p.limit,
        from_date: p.from_date, to_date: p.to_date,
        online_registration_payment: p.online_registration_payment,
      },
      // honesty: dates are accepted but never applied (no exam dates in source)
      exam_dates_in_source: false,
      excluded: out.excluded,
      total_considered: out.total_considered,
      result_count: out.results.length,
      results: out.results,
      source: loaded.snap.source ?? null,
      geocode_attribution: OSM_ATTRIBUTION,
      notice: "This service is not BAMF and does not handle exam registration. provider_url is null unless the operator's official site has been verified. official_registration_url is null unless a page is verified as an official registration page. online_registration_payment is 'verified' only for venue_ids with verified exam-registration AND online-payment quotes; otherwise 'unknown' (NOT unsupported).",
    });
  }

  const server = createHttpsOrHttpServer(async (req, res) => {
    try {
      const url = new URL(req.url ?? "/", `http://${req.headers.host ?? host}`);
      if (req.method === "OPTIONS") {
        res.writeHead(204, { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "GET, OPTIONS", "Access-Control-Allow-Headers": "*" });
        return res.end();
      }
      if (req.method !== "GET") return json(res, 405, { error: "METHOD_NOT_ALLOWED" });

      const path = url.pathname.replace(/\/+$/, "") || "/";
      if (path === "/v1/venues/search") return await handleSearch(url, res);
      if (path === "/openapi.json") {
        res.writeHead(200, { "Content-Type": "application/json; charset=utf-8", "Access-Control-Allow-Origin": "*" });
        return res.end(readFileSync(openapiPath));
      }
      if (path === "/llms.txt" || path === "/llms.txt/") {
        res.writeHead(200, { "Content-Type": "text/plain; charset=utf-8", "Access-Control-Allow-Origin": "*" });
        return res.end(readFileSync(llmsPath));
      }
      if (path === "/health" || path === "/healthz") {
        return json(res, loaded ? 200 : 503, { ok: Boolean(loaded), data_version: loaded?.snap?.data_version ?? null, error: loadError?.message ?? null });
      }
      // static files from the built site if present
      if (staticDir) {
        const rel = decodeURIComponent(path).replace(/^\/+/, "");
        const file = join(staticDir, rel === "" ? "index.html" : rel);
        if (existsSync(file) && !file.includes("..")) {
          const ext = file.split(".").pop().toLowerCase();
          const types = { html: "text/html; charset=utf-8", js: "text/javascript", css: "text/css", json: "application/json", txt: "text/plain; charset=utf-8", svg: "image/svg+xml", png: "image/png", ico: "image/x-icon" };
          res.writeHead(200, { "Content-Type": types[ext] ?? "application/octet-stream" });
          return res.end(readFileSync(file));
        }
      }
      return json(res, 404, { error: "NOT_FOUND" });
    } catch (e) {
      return json(res, 500, { error: "INTERNAL", message: String(e?.message ?? e) });
    }
  }, tls);

  await new Promise((resolve) => server.listen(port, host, resolve));
  return server;
}

function createHttpsOrHttpServer(listener, tls) {
  if (!tls) return createServer(listener);
  return createHttpsServer(tls, listener);
}

async function main() {
  const https = process.argv.includes("--https");
  let tls;
  if (https) {
    const dir = mkdtempSync(join(tmpdir(), "kaodian-tls-"));
    const key = join(dir, "key.pem"); const cert = join(dir, "cert.pem");
    // self-signed LOCALHOST dev certificate; not a secret; local testing only
    execFileSync("openssl", ["req", "-x509", "-newkey", "rsa:2048", "-nodes",
      "-keyout", key, "-out", cert, "-days", "1", "-subj", "/CN=localhost",
      "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"], { stdio: "ignore" });
    tls = { key: readFileSync(key), cert: readFileSync(cert) };
  }
  const port = Number(process.env.PORT ?? (https ? 8788 : 8787));
  const dataDir = process.env.DATA_DIR ?? join(REPO_ROOT, "public");
  const server = await startServer({
    port, host: "127.0.0.1", dataDir, tls,
    disableNetworkGeocoding: process.env.GEOCODE_NETWORK === "off",
  });
  const addr = server.address();
  console.log(`kaodian API listening on ${https ? "https" : "http"}://${addr.address}:${addr.port}`);
  console.log("GET /v1/venues/search  GET /openapi.json  GET /llms.txt");
  console.log("PRODUCTION NOTE: https://api.kaodian.94software.com is NOT live; no DNS; nothing deployed.");
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  main().catch((e) => { console.error(e); process.exit(1); });
}
