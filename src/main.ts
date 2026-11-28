import "./style.css";
import { resolveQuery, sortVenues, OSM_ATTRIBUTION, type GeoCaches, type Candidate, type LatLon } from "./geocode";
import { STATE_NAMES_ZH, BAMF_ORDER } from "./state-names";

// ------------------------- types -------------------------

interface LinkEvidence {
  url: string; quotes: string[]; verified_at: string; why_url_belongs: string;
}
interface OnlineRegistrationPayment {
  status: "verified" | "unknown";
  registration_evidence_url: string | null; payment_evidence_url: string | null;
  registration_quotes: string[]; payment_quotes: string[]; verified_at: string | null;
  why_url_belongs: string | null;
}
interface Venue {
  id: string; name_de: string; operator_name: string; state_code: string; state_name_de: string;
  district: string | null; city: string; postal_code: string | null; street_address: string; full_address: string;
  phone: string | null; email: string | null; lat: number | null; lon: number | null; geocode_status: string;
  registration_url: string | null; provider_url: string | null;
  official_registration_url?: string | null;
  provider_url_evidence?: LinkEvidence | null;
  official_registration_url_evidence?: LinkEvidence | null;
  online_registration_payment?: OnlineRegistrationPayment | null;
  source_page_url: string; source_file_url: string; source_sheet: string; source_row: number;
  source_document_date: string; retrieved_at: string; source_sha256: string; review_flag: string | null;
}
interface Manifest {
  data_version: string; retrieved_at: string; data_date: string; counts: { per_state: Record<string, number>; total: number };
  source?: any; geocode_attribution?: string; exam_dates_note?: string; license_status?: string;
}
interface Snapshot { data_version: string; retrieved_at: string; venues: Venue[]; source?: any }

// ------------------------- DOM helpers -------------------------

function el<K extends keyof HTMLElementTagNameMap>(tag: K, props?: Record<string, any>, children?: (Node | string | null | false | undefined)[]): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (props) for (const [k, v] of Object.entries(props)) {
    if (v == null) continue;
    if (k === "className") node.className = v;
    else if (k.startsWith("aria-") || k === "role") node.setAttribute(k, String(v));
    else (node as any)[k] = v;
  }
  for (const c of children ?? []) { if (c == null || c === false) continue; node.appendChild(typeof c === "string" ? document.createTextNode(c) : c); }
  return node;
}
function clear(node: HTMLElement) { node.replaceChildren(); }

// ------------------------- data -------------------------

const BASE = import.meta.env.BASE_URL;
let snapshot: Snapshot | null = null;
let manifest: Manifest | null = null;
let caches: GeoCaches = { postal: {}, city: {} };
let loadError: string | null = null;

async function fetchJson(url: string): Promise<any> {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

async function loadAll(): Promise<void> {
  loadError = null;
  try {
    // readers read ONLY the single atomic pointer (CURRENT.json) to a complete versioned group
    let group = `${BASE}data/`; // legacy flat fallback
    try {
      const ptr = await fetchJson(`${BASE}data/CURRENT.json`);
      if (ptr && ptr.group) group = `${BASE}data/${ptr.group}/`;
    } catch { /* fall back to flat layout */ }
    const [snap, man, postal, city] = await Promise.all([
      fetchJson(`${group}venues.v1.json`),
      fetchJson(`${group}manifest.json`),
      fetchJson(`${BASE}data/geocode/postal-centroids.json`).catch(() => ({})),
      fetchJson(`${BASE}data/geocode/city-centroids.json`).catch(() => ({})),
    ]);
    if (snap.data_version !== man.data_version) throw new Error("快照版本不一致");
    snapshot = snap; manifest = man; caches = { postal, city };
  } catch (e) {
    loadError = e instanceof Error ? e.message : "加载失败";
    throw e;
  }
}

// ------------------------- app state -------------------------

type SortMode = "distance" | "name";
const state = {
  query: "",
  point: null as LatLon | null,
  pointDisplay: "",
  pointVia: "",
  maxDistanceKm: null as number | null,
  stateFilter: "",
  onlyOnlineVerified: false,
  sortMode: "distance" as SortMode,
  candidates: [] as Candidate[],
  notice: null as null | { kind: string; message: string },
  geolocating: false,
  searched: false,
  showResults: false,
  loadingData: true,
};

// ------------------------- rendering -------------------------

function render(): void {
  const root = document.getElementById("app");
  if (!root) return;
  clear(root);

  root.appendChild(renderHeader());

  if (state.loadingData) {
    root.appendChild(statusBox("loading", "正在加载官方考点快照…"));
  } else if (loadError && !snapshot) {
    root.appendChild(renderLoadFailure());
  } else {
    root.appendChild(renderSearchForm());
    root.appendChild(renderNotice());
    root.appendChild(renderResults());
    if (!state.searched && !state.query) root.appendChild(renderStateDirectory());
  }

  root.appendChild(renderFooter());
}

function renderHeader(): HTMLElement {
  const hero = el("header", { className: "hero" }, [
    el("h1", {}, ["德国入籍考点通"]),
    el("p", { className: "sub" }, ["Einbürgerungstest 笔试考点 · 输入城市、邮编或地址"]),
    el("p", { className: "lead" }, [
      "按官方 BAMF 名单找最近的考点。只给出机构官方联系方式，不假造报名链接；报名请向机构确认。",
    ]),
  ]);
  return hero;
}


function onlineStatus(v: Venue): "verified" | "unknown" {
  return v.online_registration_payment?.status === "verified" ? "verified" : "unknown";
}
function isOnlineVerified(v: Venue): boolean { return onlineStatus(v) === "verified"; }

function currentResultCount(): number {
  if (!snapshot) return 0;
  let list = snapshot.venues.slice();
  if (state.stateFilter) list = list.filter((v) => v.state_code === state.stateFilter);
  if (state.onlyOnlineVerified) list = list.filter(isOnlineVerified);
  let withDist = sortVenues(list, state.point, state.sortMode);
  if (state.maxDistanceKm != null) {
    const km = state.maxDistanceKm;
    withDist = withDist.filter((v) => v.distanceKm != null && v.distanceKm <= km);
  }
  return withDist.length;
}
function singleResultNow(): boolean { return state.showResults && state.searched && currentResultCount() === 1; }

function renderSearchForm(): HTMLElement {
  const wrap = el("section", { className: "search-panel", "aria-label": "查找考点" });
  const form = el("form", { id: "search-form", className: "search-form", role: "search" });

  const label = el("label", { htmlFor: "location-input", className: "field-label" }, ["城市、邮编或地址"]);
  const input = el("input", {
    id: "location-input", type: "search", name: "location", value: state.query,
    placeholder: "例如 Berlin / 10781 / Barbarossaplatz 5, 10781 Berlin",
    autocomplete: "street-address", "aria-describedby": "location-help", enterKeyHint: "search",
  }) as HTMLInputElement;
  input.addEventListener("input", () => { state.query = input.value; });

  const help = el("p", { id: "location-help", className: "field-help" }, [
    "德国城市名、5 位邮编（含前导零）或完整地址。", OSM_ATTRIBUTION,
  ]);

  const row = el("div", { className: "search-row" }, [input]);
  const submit = el("button", { type: "submit", className: "btn primary" }, ["查找考点"]);
  const locate = el("button", { type: "button", className: "btn", id: "locate-btn", disabled: state.geolocating }, [
    state.geolocating ? "定位中…" : "使用我的位置",
  ]) as HTMLButtonElement;
  locate.addEventListener("click", () => void onLocate());
  row.appendChild(submit); row.appendChild(locate);

  form.appendChild(label); form.appendChild(row); form.appendChild(help);

  // verified online-registration-and-payment filter (always visible, not hidden in "advanced")
  const filterRow = el("div", { className: "filter-row" });
  const verifyLabel = el("label", { className: "check-field", htmlFor: "only-online-verified" });
  const verifyInput = el("input", {
    id: "only-online-verified", type: "checkbox", checked: state.onlyOnlineVerified,
  }) as HTMLInputElement;
  verifyInput.addEventListener("change", () => {
    state.onlyOnlineVerified = verifyInput.checked;
    render();
  });
  verifyLabel.appendChild(verifyInput);
  verifyLabel.appendChild(document.createTextNode("仅看已核验可在线报名并在线缴费"));
  filterRow.appendChild(verifyLabel);
  form.appendChild(filterRow);

  form.addEventListener("submit", (e) => { e.preventDefault(); void onSearch(state.query); });

  // advanced filters
  const adv = el("details", { className: "advanced" }, [el("summary", {}, ["高级筛选（最远距离 / 州 / 排序）"])]);
  const advGrid = el("div", { className: "advanced-grid" });

  const distWrap = el("div", { className: "field" });
  distWrap.appendChild(el("label", { htmlFor: "max-distance" }, ["最远距离（公里，约）"]));
  const dist = el("input", { id: "max-distance", type: "number", min: "0", step: "1", inputMode: "numeric", placeholder: "不限", value: state.maxDistanceKm ?? "" }) as HTMLInputElement;
  dist.addEventListener("change", () => {
    const v = dist.value.trim();
    state.maxDistanceKm = v === "" ? null : Math.max(0, Number(v) || 0);
    render();
  });
  distWrap.appendChild(dist); advGrid.appendChild(distWrap);

  const stateWrap = el("div", { className: "field" });
  stateWrap.appendChild(el("label", { htmlFor: "state-filter" }, ["联邦州（高级）"]));
  const sel = el("select", { id: "state-filter" }) as HTMLSelectElement;
  sel.appendChild(el("option", { value: "" }, ["全部 16 州"]));
  for (const c of BAMF_ORDER) sel.appendChild(el("option", { value: c }, [`${STATE_NAMES_ZH[c]} · ${c}`]));
  sel.value = state.stateFilter;
  sel.addEventListener("change", () => { state.stateFilter = sel.value; render(); });
  stateWrap.appendChild(sel); advGrid.appendChild(stateWrap);

  const sortWrap = el("div", { className: "field" });
  sortWrap.appendChild(el("label", { htmlFor: "sort-mode" }, ["排序"]));
  const sortSel = el("select", { id: "sort-mode" }) as HTMLSelectElement;
  sortSel.appendChild(el("option", { value: "distance" }, ["按直线距离（默认）"]));
  sortSel.appendChild(el("option", { value: "name" }, ["按名称"]));
  sortSel.value = state.sortMode;
  sortSel.addEventListener("change", () => { state.sortMode = sortSel.value as SortMode; render(); });
  sortWrap.appendChild(sortSel);
  if (!singleResultNow()) advGrid.appendChild(sortWrap); // single result: no extra sorting controls

  adv.appendChild(advGrid); wrap.appendChild(form); wrap.appendChild(adv);

  // exam-date honesty (we do NOT offer "按近期考试" sorting)
  wrap.appendChild(el("p", { className: "field-help date-note", role: "note" }, [
    "官方 BAMF 名单没有考试日期/场次，无法按近期考试排序或筛选；请向机构确认具体考试安排。",
  ]));
  return wrap;
}

function statusBox(kind: string, message: string): HTMLElement {
  return el("div", { className: `notice notice-${kind}`, role: kind === "error" ? "alert" : "status", "aria-live": "polite" }, [message]);
}

function renderLoadFailure(): HTMLElement {
  const box = el("div", { className: "notice notice-error", role: "alert" });
  box.appendChild(el("p", {}, ["考点数据加载失败。", el("strong", {}, [loadError ?? ""])]));
  const snapDate = manifest?.retrieved_at ?? snapshot?.retrieved_at;
  if (snapDate) box.appendChild(el("p", { className: "field-help" }, [`已有快照日期：${snapDate}（未更新，不冒充最新数据）`]));
  const retry = el("button", { type: "button", className: "btn primary" }, ["重试"]);
  retry.addEventListener("click", () => void bootstrap());
  box.appendChild(retry);
  box.appendChild(el("p", { className: "field-help" }, ["也可以直接访问 BAMF 官方入口：", el("a", { href: BAMF_ENTRY, target: "_blank", rel: "noopener" }, ["BAMF 入籍说明"])]));
  return box;
}

const BAMF_ENTRY = "https://www.bamf.de/DE/Themen/Integration/ZugewanderteTeilnehmende/Einbuergerung/einbuergerung-node.html";

function renderNotice(): HTMLElement {
  const wrap = el("div", { id: "notice-region", "aria-live": "polite" });
  // candidates (ambiguous address)
  if (state.candidates.length) {
    const box = el("div", { className: "notice notice-warn", role: "status" }, [el("p", {}, ["地址不够明确，请选择一个候选位置："])]);
    const list = el("ul", { className: "candidate-list" });
    for (const c of state.candidates) {
      const li = el("li");
      const b = el("button", { type: "button", className: "btn" }, [(c.display ?? "") + (c.state_code ? ` (${c.state_code})` : "")]);
      b.addEventListener("click", () => { void onPickCandidate(c); });
      li.appendChild(b); list.appendChild(li);
    }
    box.appendChild(list);
    const retry = el("button", { type: "button", className: "btn", onclick: () => { state.candidates = []; render(); } }, ["重新输入"]);
    box.appendChild(retry); wrap.appendChild(box);
  }
  if (state.notice) wrap.appendChild(statusBox(state.notice.kind, state.notice.message));
  return wrap;
}

function renderResults(): HTMLElement {
  const wrap = el("section", { className: "results", id: "results", "aria-label": "考点结果" });
  if (!snapshot) return wrap;
  if (!state.searched || !state.showResults) return wrap; // initial / not-found / ambiguous handled elsewhere

  let list = snapshot.venues.slice();
  if (state.stateFilter) list = list.filter((v) => v.state_code === state.stateFilter);
  if (state.onlyOnlineVerified) list = list.filter(isOnlineVerified);
  let withDist = sortVenues(list, state.point, state.sortMode);

  let excludedNoCoord = 0, excludedBeyond = 0;
  if (state.maxDistanceKm != null) {
    const km = state.maxDistanceKm;
    const filtered = withDist.filter((v) => {
      if (v.distanceKm == null) { excludedNoCoord++; return false; }
      if (v.distanceKm > km) { excludedBeyond++; return false; }
      return true;
    });
    withDist = filtered;
  }

  // status bar: provenance + counts (screen-reader readable)
  const meta = el("p", { className: "results-meta", role: "status", "aria-live": "polite" });
  const scopeParts = [
    state.pointDisplay ? `位置：${state.pointDisplay}` : "未定位到坐标（按名称排序，距离待核实）",
    state.stateFilter ? `州：${STATE_NAMES_ZH[state.stateFilter]}` : "全部 16 州",
    state.maxDistanceKm != null ? `最远约 ${state.maxDistanceKm} km` : "距离不限",
    state.onlyOnlineVerified ? "仅已核验可在线报名并在线缴费" : "不限报名缴费状态",
  ];
  meta.textContent = `${scopeParts.join(" · ")} — 共 ${withDist.length} 个考点`;
  wrap.appendChild(meta);

  if (state.maxDistanceKm != null && (excludedNoCoord || excludedBeyond)) {
    wrap.appendChild(el("p", { className: "field-help" }, [
      `已排除：${excludedBeyond} 个超过最远距离，${excludedNoCoord} 个无坐标无法计算距离（设最远距离时不混入）。`,
    ]));
  }

  // provenance snapshot stamp (signature element)
  if (manifest) {
    const stamp = el("p", { className: "provenance-stamp" }, [
      el("span", { className: "stamp-dot", "aria-hidden": "true" }),
      `官方快照 ${manifest.data_version} · 检索 ${manifest.retrieved_at} · 来源 BAMF`,
    ]);
    wrap.appendChild(stamp);
  }

  if (withDist.length === 0) {
    const box = el("div", { className: "notice notice-warn empty-state", role: "status" });
    box.appendChild(el("p", {}, [`没有符合条件的考点。当前范围：${scopeParts.join(" · ")}。`]));
    const actions = el("div", { className: "actions" });
    if (state.maxDistanceKm != null) {
      const b = el("button", { type: "button", className: "btn" }, ["扩大距离 / 去掉最远距离"]);
      b.addEventListener("click", () => { state.maxDistanceKm = null; render(); }); actions.appendChild(b);
    }
    const clear = el("button", { type: "button", className: "btn" }, ["清除条件"]);
    clear.addEventListener("click", () => { state.maxDistanceKm = null; state.stateFilter = ""; state.onlyOnlineVerified = false; state.point = null; state.pointDisplay = ""; render(); }); actions.appendChild(clear);
    box.appendChild(actions); wrap.appendChild(box);
    return wrap;
  }

  // single result: full display, no extra sorting controls
  const single = withDist.length === 1;
  if (single) wrap.appendChild(el("p", { className: "field-help" }, ["只有一个符合条件的考点。"]));

  const grid = el("div", { className: single ? "venue-grid single" : "venue-grid" });
  for (const v of withDist) grid.appendChild(renderVenue(v));
  wrap.appendChild(grid);
  return wrap;
}

function renderVenue(v: Venue & { distanceKm: number | null }): HTMLElement {
  const card = el("article", { className: "venue-card" });
  const head = el("div", { className: "venue-head" });
  head.appendChild(el("span", { className: "region-tag" }, [`${STATE_NAMES_ZH[v.state_code] ?? v.state_code} · ${v.state_code}`]));
  // distance chip
  const dist = v.distanceKm == null
    ? el("span", { className: "dist dist-unknown" }, ["距离待核实"])
    : el("span", { className: "dist" }, [`约 ${formatKm(v.distanceKm)} km`, el("span", { className: "dist-note" }, ["直线"])]);
  head.appendChild(dist);
  card.appendChild(head);

  card.appendChild(el("h3", {}, [v.name_de]));

  const dl = el("dl");
  addRow(dl, "地址", v.full_address || "—");
  if (v.district) addRow(dl, "区/县", v.district);
  addRow(dl, "州", `${STATE_NAMES_ZH[v.state_code] ?? v.state_code} (${v.state_name_de})`);
  // phone
  const phoneDd = el("dd");
  if (v.phone) phoneDd.appendChild(el("a", { href: `tel:${v.phone.replace(/[^\d+]/g, "")}` }, [v.phone]));
  else phoneDd.appendChild(document.createTextNode("原表未提供"));
  dl.appendChild(el("dt", {}, ["电话"])); dl.appendChild(phoneDd);
  // email
  const emailDd = el("dd");
  if (v.email) emailDd.appendChild(el("a", { href: `mailto:${v.email}` }, [v.email]));
  else emailDd.appendChild(document.createTextNode("原表未提供"));
  dl.appendChild(el("dt", {}, ["邮箱"])); dl.appendChild(emailDd);
  card.appendChild(dl);

  // official contact + provenance
  const actions = el("div", { className: "actions" });
  const copy = el("button", { type: "button", className: "btn" }, ["复制联系信息"]);
  copy.addEventListener("click", () => void copyContact(v, copy));
  actions.appendChild(copy);
  // official institution site ONLY when the URL itself has verified evidence
  if (v.provider_url && v.provider_url_evidence?.url === v.provider_url) {
    actions.appendChild(el("a", { className: "btn", href: v.provider_url, target: "_blank", rel: "noopener" }, ["机构官网"]));
  }
  // verified registration page link only when online registration AND payment is verified
  const online = onlineStatus(v);
  const regUrl = v.official_registration_url ?? v.registration_url ?? null;
  if (online === "verified" && regUrl) {
    actions.appendChild(el("a", { className: "btn primary", href: regUrl, target: "_blank", rel: "noopener" }, ["已核验的报名页（可在线缴费）"]));
  }
  // NO fake 报名 link for unverified venues; fall back to BAMF source + contacts.
  actions.appendChild(el("a", { className: "btn", href: v.source_file_url, target: "_blank", rel: "noopener" }, ["BAMF 官方文件"]));
  actions.appendChild(el("a", { className: "btn", href: v.source_page_url, target: "_blank", rel: "noopener" }, ["BAMF 州页面"]));
  card.appendChild(actions);

  // online registration + payment status: verified / pending (unknown is NOT unsupported)
  const statusP = el("p", { className: online === "verified" ? "online-status verified" : "online-status" }, [
    "在线报名及缴费：",
    el("strong", {}, [online === "verified" ? "已核验" : "待核实"]),
  ]);
  if (online === "verified" && regUrl) {
    statusP.appendChild(document.createTextNode(" · "));
    statusP.appendChild(el("a", { href: regUrl, target: "_blank", rel: "noopener" }, ["已核验的报名页"]));
  }
  card.appendChild(statusP);

  // transparent evidence: exact quotes, date, and why the URL belongs to this venue
  const ev = v.online_registration_payment;
  const evParts: HTMLElement[] = [];
  if (online === "verified" && ev) {
    if (ev.verified_at) evParts.push(el("p", { className: "field-help" }, [`核验日期：${ev.verified_at}`]));
    for (const q of ev.registration_quotes ?? []) evParts.push(el("blockquote", { className: "evidence-quote" }, [q]));
    for (const q of ev.payment_quotes ?? []) evParts.push(el("blockquote", { className: "evidence-quote" }, [q]));
    if (ev.why_url_belongs) evParts.push(el("p", { className: "field-help" }, [ev.why_url_belongs]));
  } else if (v.provider_url_evidence) {
    evParts.push(el("p", { className: "field-help" }, [`机构官网核验日期：${v.provider_url_evidence.verified_at}（仅网址，不代表可在线报名或缴费）`]));
  }
  if (evParts.length) {
    const details = el("details", { className: "evidence" }, [el("summary", {}, ["核对依据"])]);
    for (const p of evParts) details.appendChild(p);
    card.appendChild(details);
  }

  const src = el("p", { className: "source-line" }, [
    `来源：BAMF ${v.source_sheet} 第 ${v.source_row} 行 · 文件日期 ${v.source_document_date} · 检索 ${v.retrieved_at}`,
  ]);
  card.appendChild(src);
  card.appendChild(el("p", { className: "field-help" }, ["请向机构确认报名方式。本站不收报名资料、不接支付。"]));
  if (v.review_flag) card.appendChild(el("p", { className: "field-help review" }, [`人工核查提示：${v.review_flag}`]));
  if (v.distanceKm == null) card.appendChild(el("p", { className: "field-help" }, ["距离待核实：该考点没有经核实的坐标。"]));
  return card;
}

function addRow(dl: HTMLElement, dt: string, dd: string) { dl.appendChild(el("dt", {}, [dt])); dl.appendChild(el("dd", {}, [dd])); }
function formatKm(km: number): string { return km < 1 ? km.toFixed(2) : km.toFixed(1); }

async function copyContact(v: Venue, btn: HTMLButtonElement): Promise<void> {
  const block = [v.name_de, v.full_address, v.phone ? `Tel: ${v.phone}` : "", v.email ? `E-Mail: ${v.email}` : "", `BAMF: ${v.source_file_url}`].filter(Boolean).join("\n");
  try { await navigator.clipboard.writeText(block); const t = btn.textContent; btn.textContent = "已复制"; setTimeout(() => { btn.textContent = t; }, 1500); }
  catch { window.prompt("请手动复制", block); }
}

function renderStateDirectory(): HTMLElement {
  const wrap = el("section", { className: "state-directory", "aria-label": "可选州目录" });
  wrap.appendChild(el("h2", {}, ["或先选择联邦州（16 州官方目录）"]));
  wrap.appendChild(el("p", { className: "field-help" }, ["未输入时可直接按州浏览；输入城市/邮编/地址或定位后按直线距离排序。"]));
  const grid = el("div", { className: "state-grid", role: "group", "aria-label": "德国十六个联邦州" });
  for (const c of BAMF_ORDER) {
    const count = manifest?.counts?.per_state?.[c];
    const b = el("button", { type: "button", className: "state-card" }, [
      el("span", { className: "zh" }, [STATE_NAMES_ZH[c] ?? c]),
      el("span", { className: "de" }, [c]),
      count != null ? el("span", { className: "count" }, [`官方名单 ${count} 个`]) : null,
    ]);
    b.addEventListener("click", () => { state.stateFilter = c; state.searched = true; state.showResults = true; render(); });
    grid.appendChild(b);
  }
  wrap.appendChild(grid);
  return wrap;
}

function renderFooter(): HTMLElement {
  const f = el("footer", { className: "site-footer" });
  f.appendChild(el("p", {}, [
    "信息来自 BAMF 官方公开名单；本站不是 BAMF，不办理报名，不保证考试场次或资格；报名以各机构及外管局最新规定为准。",
  ]));
  f.appendChild(el("p", {}, [
    "考点坐标为派生数据（OpenStreetMap Nominatim，© OpenStreetMap contributors，ODbL 1.0），距离为“约”直线距离，非行车时间。",
  ]));
  f.appendChild(el("p", {}, [
    "官方入口：", el("a", { href: BAMF_ENTRY, target: "_blank", rel: "noopener" }, ["BAMF 入籍说明 / Downloads"]), " · ",
    el("a", { href: `${BASE}llms.txt` }, ["/llms.txt（机器可读说明）"]),
  ]));
  return f;
}

// ------------------------- actions -------------------------

async function onSearch(query: string): Promise<void> {
  if (!snapshot) return;
  const trimmed = query.trim();
  state.query = query;
  state.candidates = []; state.notice = null;

  if (!trimmed) {
    // empty input state (not a search)
    state.notice = { kind: "warn", message: "请输入城市、5 位邮编或地址，或使用“使用我的位置”。" };
    state.searched = false; state.showResults = false; render(); return;
  }

  const res = await resolveQuery(trimmed, { caches, venues: snapshot.venues as any, allowNetwork: navigator.onLine !== false });
  state.searched = true;
  switch (res.kind) {
    case "empty":
      state.notice = { kind: "warn", message: "请输入城市、5 位邮编或地址。" }; state.showResults = false; break;
    case "ambiguous":
      // multiple candidates: ask user to pick; don't guess
      state.candidates = res.candidates; state.notice = null; state.showResults = false; break;
    case "not_found":
      // address not found: distinct from no-match-after-filters; prompt re-entry
      state.point = null; state.pointDisplay = "";
      state.notice = { kind: "error", message: res.message + "（可重新输入，或从候选中选择；也可改用“使用我的位置”。）" };
      state.showResults = false; break;
    case "unverified":
      // street couldn't be verified; NOT silently a postal centroid; suggest postal/city/geolocation
      state.point = null; state.pointDisplay = "";
      state.notice = { kind: "warn", message: res.message + (res.suggestion ? `（${res.suggestion}，或“使用我的位置”。）` : "") };
      state.candidates = res.candidates ?? [];
      state.showResults = false; break;
    case "ok":
      state.point = res.point; state.pointDisplay = res.display; state.pointVia = res.via;
      state.showResults = true;
      if (!res.point) state.notice = { kind: "warn", message: "该位置无法获得坐标，将按名称排序，距离待核实。" };
      break;
  }
  render();
}

async function onPickCandidate(c: Candidate): Promise<void> {
  state.candidates = []; state.notice = null;
  state.point = { lat: c.lat, lon: c.lon }; state.pointDisplay = c.display ?? ""; state.pointVia = "address";
  state.searched = true; state.showResults = true; render();
}

async function onLocate(): Promise<void> {
  if (!navigator.geolocation) {
    state.notice = { kind: "error", message: "此浏览器不支持定位；请手动输入城市、邮编或地址。" }; render(); return;
  }
  state.geolocating = true; state.notice = null; render();
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      state.geolocating = false;
      state.point = { lat: pos.coords.latitude, lon: pos.coords.longitude };
      state.pointDisplay = "我的位置（浏览器定位）"; state.pointVia = "geolocation";
      state.searched = true; state.showResults = true; state.notice = null; render();
    },
    (err) => {
      state.geolocating = false;
      const msg =
        err.code === err.PERMISSION_DENIED ? "定位被拒绝。请允许定位权限，或手动输入城市、邮编或地址。" :
        err.code === err.TIMEOUT ? "定位超时。请重试，或手动输入城市、邮编或地址。" :
        "定位不可用。请手动输入城市、邮编或地址。";
      state.notice = { kind: "error", message: msg }; render(); // manual input still available
    },
    { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 }
  );
}

// ------------------------- bootstrap -------------------------

async function bootstrap(): Promise<void> {
  state.loadingData = true; render();
  try {
    await loadAll();
    state.loadingData = false; render();
  } catch {
    state.loadingData = false; render();
  }
}

void bootstrap();
