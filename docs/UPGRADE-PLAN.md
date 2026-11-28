# 德国入籍考点通升级计划

核验日期：2026-11-28。本文是实施与评审依据，不表示已取得 BAMF 数据转载许可，也不表示站点已更新。任何考点事实以当次可追溯的 BAMF 文件为准。

## 1. 现状与事实基线

- 仓库是 Vite + TypeScript 静态站。`data/raw-source.txt` 是没有出处 URL、抓取日期的旧页面文本，`scripts/parse_source.py` 按标题和固定行位解析成 `public/data/venues.json`。现有 JSON 为 16 州、706 条；`listedCount` 与各州解析条数相等，但这只验证了旧文本内部，不验证 BAMF 的完整性或时效性。旧字段为名称、区域、地址、电话、邮箱；没有单独邮编、坐标、来源、报名链接或考试日期。部分原文把街道、邮编和城市连在一起。
- `src/main.ts` 先让用户选联邦州，再选区域或按名称、地址、电话等关键词过滤；结果没有距离、时间排序、定位或报名入口。数据加载失败只显示错误文字。页面没有供代理调用的接口或机器可读说明。
- `.github/workflows/deploy.yml` 在推送 `main`/`master` 后用 Actions 构建 `dist` 并部署 Pages；`public/CNAME` 为 `kaodian.94software.com`，Vite 使用相对 `base`。2026-11-28 的 GitHub Pages API 返回 `source: main /`、`build_type: workflow`、`cname: kaodian.94software.com`、`https_enforced: false`。因此“main 根目录”是 Pages 源设置，实际产物由工作流发布。线上自定义域名在本机可能被错误解析，不能凭无法打开或旧站内容推断 BAMF 数据。

## 2. BAMF 官方来源与数量

发布机构：德国联邦移民与难民局（Bundesamt für Migration und Flüchtlinge，BAMF）。[入籍说明页](https://www.bamf.de/DE/Themen/Integration/ZugewanderteTeilnehmende/Einbuergerung/einbuergerung-node.html) 的“Downloads”链接到各州的“Prüfstellen in …”页面；目前没有在该入口发现单份全国总表。以下为 2026-11-28 **直接打开各州页面、按其当前下载链接获取 XLSX 并读取工作表**的结果。日期是州页面可见的 `Datum`，并非推断出的每行生效日；“城市”是州内 `Ort` 去重数，“承办方”是 `Name(n) der Prüfstelle` 文本去重数，并非法律实体去重。

| 州 | BAMF 页面日期 | 考点行 | 城市 | 承办方名称 | 当前官方文件 URL |
|---|---:|---:|---:|---:|---|
| Brandenburg (BB) | 2026-09-16 | 19 | 19 | 19 | [Pruefstellen-BB.xlsx](https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-BB.xlsx?__blob=publicationFile&v=13) |
| Berlin (BE) | 2026-09-11 | 12 | 1 | 12 | [Pruefstellen-BE.xlsx](https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-BE.xlsx?__blob=publicationFile&v=13) |
| Baden-Württemberg (BW) | 2026-09-21 | 66 | 59 | 66 | [Pruefstellen-BW.xlsx](https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-BW.xlsx?__blob=publicationFile&v=53) |
| Bayern (BY) | 2026-09-23 | 116 | 102 | 115 | [Pruefstellen-BY.xlsx](https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-BY.xlsx?__blob=publicationFile&v=77) |
| Bremen (HB) | 2026-09-21 | 2 | 2 | 2 | [Pruefstellen-HB.xlsx](https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-HB.xlsx?__blob=publicationFile&v=7) |
| Hessen (HE) | 2026-11-12 | 60 | 33 | 60 | [Pruefstellen-HE.xlsx](https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-HE.xlsx?__blob=publicationFile&v=41) |
| Hamburg (HH) | 2026-11-25 | 8 | 1 | 8 | [Pruefstellen-HH.xlsx](https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-HH.xlsx?__blob=publicationFile&v=23) |
| Mecklenburg-Vorpommern (MV) | 2026-09-18 | 16 | 12 | 16 | [Pruefstellen-MV.xlsx](https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-MV.xlsx?__blob=publicationFile&v=17) |
| Niedersachsen (NI) | 2026-09-24 | 71 | 55 | 71 | [Pruefstellen-NI.xlsx](https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-NI.xlsx?__blob=publicationFile&v=45) |
| Nordrhein-Westfalen (NW) | 2026-11-18 | 176 | 125 | 174 | [Pruefstellen-NW.xlsx](https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-NW.xlsx?__blob=publicationFile&v=69) |
| Rheinland-Pfalz (RP) | 2026-09-22 | 53 | 38 | 53 | [Pruefstellen-RP.xlsx](https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-RP.xlsx?__blob=publicationFile&v=25) |
| Schleswig-Holstein (SH) | 2026-09-10 | 1 | 1 | 1 | [Pruefstellen-SH.xlsx](https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-SH.xlsx?__blob=publicationFile&v=6) |
| Saarland (SL) | 2026-09-18 | 10 | 10 | 10 | [Pruefstellen-SL.xlsx](https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-SL.xlsx?__blob=publicationFile&v=7) |
| Sachsen (SN) | 2026-09-22 | 29 | 15 | 29 | [Pruefstellen-SN.xlsx](https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-SN.xlsx?__blob=publicationFile&v=26) |
| Sachsen-Anhalt (ST) | 2026-09-10 | 19 | 15 | 19 | [Pruefstellen-ST.xlsx](https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-ST.xlsx?__blob=publicationFile&v=12) |
| Thüringen (TH) | 2026-09-23 | 4 | 3 | 4 | [Pruefstellen-TH.xlsx](https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-TH.xlsx?__blob=publicationFile&v=12) |
| **全国合计** | 抓取 2026-11-28 | **662** | **491 个州+城市组合** | **657 个不同名称** | **16 份 XLSX** |

计数口径：每份文件取标题下的表头行，计其后 `Name der Prüfstelle` 或 `Namen der Prüfstelle` 非空的行；忽略格式化空行、标题和空工作表，不按名称合并同名异址。这个 662 与本站旧数据 706 相差 44；不得自动把旧记录补入 BAMF 快照。BAMF 表中的“考点地址”是机构联系地址，未证明每一场考试都在该处举行。

### 原表字段与缺项

16 份表的共同业务字段是 `PLZ`、`Ort`、`Name der Prüfstelle`（柏林/图林根为复数 `Namen`）、`Straße`、`Telefon`、`E-Mail`；多数另有 `Kreis / kreisfreie Stadt`，黑森多 `Kennziffer`、`Regionalstelle`，柏林无 Kreis 列。首列有 `Spalte 1`、`Reg.-Bez.` 等差异，不能靠固定列序解析。16 表均无**考试日期、具体场次、剩余名额、报名 URL** 列，也没有标记为报名入口的链接。BY/NW 各有一个网站地址落在 `E-Mail` 单元格，但它们也不能直接当作报名页。地址、邮编、电话有列；当前有效行中街道、城市都有值，邮编缺 1 条、电话缺 37 条、邮箱缺 12 条。若未来表增加时间字段，须另做来源核验后才能启用时间匹配。

质量例子：若把 Excel 数值型邮编直接转字符串，BB 的 `03130`、SN 的 `09112`、ST 的 `06108` 等会丢前导零；要按单元格数字格式恢复并保留原值。RP 有 1 条邮编空白。SN 表中有一条机构名带 Bitterfeld/Wolfen，地理归属看起来异常；先按官方州文件保留并标记人工核查，不能擅自移动州。以上均不以旧站数据填空。

### 使用条件与发布门槛

BAMF [入籍页](https://www.bamf.de/DE/Themen/Integration/ZugewanderteTeilnehmende/Einbuergerung/einbuergerung-node.html) 明确供公众下载各州名单，并说明可向考点报名；但页面及已查看的 [Impressum](https://www.bamf.de/DE/Service/Impressum/impressum.html) **没有找到适用于这 16 份名单的整表转载许可、许可标识、定期自动抓取授权或频率规定**。Impressum 的完整性/时效性免责声明不构成转载许可；图片使用说明也不适用于 XLSX。现状是“许可未核实”，不是已证明禁止或允许。正式发布完整衍生清单、开通定时抓取或 Agent 全量查询前，向 BAMF 确认转载、转换、自动更新频率、署名方式及联系方式的使用范围，并保存回复供评审。未获明确依据时，公开页面可链接 BAMF 入口与州文件、说明如何自行联系机构；本地审核可处理下载文件，但不将全表推送上线。不能把公开可下载等同于开放数据许可。

## 3. 数据模型和可重复更新

目标快照为版本化 `venues.v1.json` 和 `manifest.json`。每条记录：`id`（州码+官方名称+邮编+街道规范化后确定性生成，碰撞需人工处理）、`name_de`、`operator_name`（原表“Prüfstelle”名称；如无独立承办方字段则同名）、`state_code`、`district`（可空）、`city`、`postal_code`（5 位字符串，可空）、`street_address`、`full_address`、`phone`/`email`（可空）、`lat`/`lon`（可空）、`geocode_status`、`registration_url`（可空，仅核实为官方报名页）、`provider_url`（可空，仅核实为承办方官方入口）、`source_page_url`、`source_file_url`、`source_sheet`、`source_row`、`source_document_date`、`retrieved_at`、`source_sha256`。另存人工补充链接各自的来源 URL、核验日期和状态，不能伪称来自 BAMF。公开数据和 API 都声明快照日期；每条可由文件 URL、哈希、工作表、行号追溯。

更新器的确定步骤：

1. 从 BAMF 入籍页解析 16 个州页面，再从州页面解析当前 XLSX URL 与可见 `Datum`；不得固定 `v=` 版本号。取得使用许可前只支持人工触发，不做定时抓取。
2. 下载到临时目录，核对 HTTP 200、XLSX 类型、可读工作簿、标题州名、表头必需字段和文件 SHA-256。按列名映射，不按列号；邮编按显示格式保留前导零，保留空值和原始文本。无效文件、少州、重复来源行、表头变化或异常行使任务失败并提示人工复核。
3. 生成候选快照及差异报告（增删改、各州数量、缺字段、重复地址、异常邮编），与上次已发布快照比对；数量显著变化（初始基线见上表）、官方页面改版或来源日期回退必须人工批准。每行记录来源指针，未核实的新 URL 不混入 `registration_url`。
4. 在确定许可和差异复核后，原子化提升候选版本：同一版本号/摘要同时用于页面静态 JSON、Agent 服务及 manifest。任何抓取、解析、核验、部署失败都**不更新** `retrieved_at` 或 `data_date`，不把旧快照显示成“今天已更新”；用户可看到旧版本日期及更新失败状态。留存已批准的上一版以便回滚。

地址坐标是派生数据，不能冒充 BAMF 原字段。先用德国范围地理编码服务对机构地址批量编码，缓存结果、坐标来源/时间与置信度；低置信度或失败留空并进入人工队列，不修改 BAMF 原始地址。运行时地址解析选用有明确生产用量条款的托管地理编码服务，密钥只放服务端环境变量；城市/邮编歧义显示候选让用户确认，不向前端暴露密钥。距离为两点的球面直线距离，标注“约”，不是行车时间；没有坐标的条目排在有距离者之后，设最远距离时排除并说明原因。

## 4. 中文页面流程

首屏直接给“城市、邮编或地址”输入与定位按钮；用户选择地理编码候选后显示附近考点，默认按直线距离升序。可设最远距离、切换按名称排序；州筛选可保留为高级入口。由于官方表没有考试日程，界面不提供虚假的“按近期场次”排序；日期输入若保留，只显示“官方名单无考试日期，需到机构确认”，不把它当成匹配依据。每项显示机构、完整地址、州、电话/邮箱、距离或“距离待核实”、BAMF 来源与文件日期。已核实的官方报名页才显示“前往报名”；否则显示已核实的机构官网，仍无官网则给 BAMF 文件入口及原表电话/邮箱，并写明“请向机构确认报名方式”。本站不收报名资料、不接支付。

状态覆盖：初始未输入时显示地点输入和可选州目录；无匹配时说明筛选范围并给“扩大距离/清除条件”；地址找不到或多义时提示重输/选择候选；定位被拒、超时或不可用时保留手动输入；只有一个考点时直接完整显示该项，不做多余排序控件；数据加载失败显示错误、快照日期（若可用）和重试入口，不拿旧数据伪装新数据。移动端列表能直接扫描地址、距离和联系动作，定位仅在点击后请求权限。

## 5. Personal Agent 契约

选择 **REST + OpenAPI**，另在 Pages 根目录提供 `/llms.txt` 的人类可读说明。Muse、Grokbot 等只需一次 HTTP 请求和标准 JSON/OpenAPI，部署与调试比自建 MCP 服务轻；需要 MCP 的客户端可在后续将同一 REST 契约薄封装成一个 `search_venues` 工具，不形成第二套匹配逻辑。GitHub Pages 只能托管静态文件，不能执行带地理编码和排序的查询；计划在独立的 HTTPS 边缘函数上提供拟定地址 `https://api.kaodian.94software.com/v1/venues/search` 与 `/openapi.json`。域名/函数尚不存在，部署时需配置 DNS、跨域、限流和监控；服务读取与 Pages 同版本的已批准数据快照，版本不一致即报错，不混用快照。

`GET /v1/venues/search` 参数：`address`、`postal_code`、或成对的 `lat`+`lon` **三选一**；`from_date`、`to_date`（ISO 8601，可选且必须成对）、`max_distance_km`（正数，可选，默认不限制）、`limit`（1–50，默认 10）。地点限定德国；无效邮编/坐标/日期返回 400，地理编码多义返回 409 和候选地点，地理编码失败返回 422，快照不可用返回 503。响应按 `distance_km` 升序、再按 `id` 稳定排序；只用有坐标的点执行距离阈值。响应包含 `data_version`、`retrieved_at`、`date_constraint_applied`、`ranking_basis`、`warnings` 和每项的 `name`、`address`、`postal_code`、`state`、`operator`、`distance_km`、`official_registration_url`（可空）、`provider_url`（可空）、`source_url`、`source_document_date`、`source_retrieved_at`、`date_fit`。日期范围被提交时，由于 BAMF 无场次数据，服务**不筛日期**，设 `date_constraint_applied: false`、每项 `date_fit: "unknown"`、`warnings: ["EXAM_DATES_NOT_IN_SOURCE"]`；不能声称满足所选时间。无日期范围时 `date_fit` 仍为 `unknown`。响应 `source_url` 指向该条所在的确切 XLSX，`official_registration_url` 绝不填普通官网或 BAMF 来源页。说明文本列明字段含义、距离口径、日期限制、来源和联系方式；OpenAPI 3.1 描述参数互斥、可空字段、状态码与示例。

示例请求（合同示意，服务尚未部署）：

```http
GET /v1/venues/search?postal_code=10781&max_distance_km=10&from_date=2027-01-01&to_date=2027-01-31&limit=1
Host: api.kaodian.94software.com
```

示例响应中的机构和地址取自 2026-11-28 检查的 BE 文件第 11 行；`distance_km` 是**格式示例值，不是实测或当前服务结果**：

```json
{
  "data_version": "example-2026-11-28",
  "retrieved_at": "2026-11-28",
  "date_constraint_applied": false,
  "ranking_basis": "straight_line_distance_km",
  "warnings": ["EXAM_DATES_NOT_IN_SOURCE"],
  "results": [
    {
      "id": "be-example-row-11",
      "name": "VHS Berlin-Tempelhof-Schöneberg",
      "address": "Barbarossaplatz 5, 10781 Berlin",
      "postal_code": "10781",
      "state": "BE",
      "operator": "VHS Berlin-Tempelhof-Schöneberg",
      "distance_km": 1.2,
      "official_registration_url": null,
      "provider_url": null,
      "source_url": "https://www.bamf.de/SharedDocs/Anlagen/DE/Integration/Einbuergerung/Pruefstellen-BE.xlsx?__blob=publicationFile&v=13",
      "source_document_date": "2026-09-11",
      "source_retrieved_at": "2026-11-28",
      "date_fit": "unknown"
    }
  ]
}
```

正式示例测试要从生成快照取 ID 和距离，不硬编码示意值。若 `official_registration_url` 为空，代理应给出 `provider_url` 或 BAMF 来源/机构联系方式并说明需自行确认报名。`/llms.txt` 和 OpenAPI 都写明本站不是 BAMF，也不处理考试报名。

## 6. 实现切片与可观察验收

顺序是**先数据，再给人用的选点，最后 Agent 接口**。每片在独立分支评审，未通过许可与数据审查不发布完整列表到 `main`。

1. 数据：实现 16 文件下载、列名适配、源行溯源、清洗和差异报告；核实许可后生成版本快照。验收：用 2026-11-28 的 16 份官方文件重跑得到逐州 `19,12,66,116,2,60,8,16,71,176,53,1,10,29,19,4`、合计 662；任意输出行可定位到文件 URL/哈希/工作表/行号；前导零邮编保持 5 位，RP 空邮编保留空；断掉任一下载或改掉表头时命令非零退出且已发布快照/日期不变；许可凭据和来源署名经评审核实。
2. 人用页面：接同一快照做地点输入、定位、候选确认、距离排序和官方联系入口。验收：城市/邮编/定位三种输入均能找到同一邻近考点；距离与阈值可复算；初始、无结果、多义地址、定位失败、唯一结果、加载失败均有明确且可操作的状态；无报名 URL 时不出现“报名”假链接；屏幕阅读器能读到输入标签、结果数量和错误；手机与桌面均能完成从输入到打开官方联系入口的流程。
3. Agent：部署独立 HTTPS 查询函数，发布 OpenAPI 3.1 和 `/llms.txt`，用同版快照。验收：OpenAPI 校验请求/响应通过；三种地点输入各返回稳定距离排序、来源 URL/日期和可空报名 URL；非法输入、多义地点、无结果、服务失败有规定状态；带日期的请求明确返回 `date_constraint_applied=false` 和 `EXAM_DATES_NOT_IN_SOURCE`；最远距离不会混入无坐标或超限考点；页面与 API 的 `data_version` 一致。用普通 HTTP 客户端即可运行，不依赖浏览器。

## 7. 风险与未核实事项

- **许可门槛**：尚未发现明确整表转载/定时抓取授权；需 BAMF 答复或可记录的法律依据，未确定前不上线全量官方名单和自动抓取。机构官网/报名页也要逐条核验，不能从邮箱域名猜 URL。
- **官方改版与源数据错误**：入口、文件版本、列名和州内行数会变；强校验、差异评审、来源指针、失败保留旧版并明确标旧。BAMF 自身声明不保证文件完整和最新，本站不能承诺场次或资格。
- **地理编码与隐私**：地址质量、前导零和歧义会影响排序；记录置信度、允许人工修正派生坐标，保持原表地址不变。用户定位只在授权后使用，查询日志不长期保存精确地址/坐标；托管地理编码商的许可、费用和数据处理安排在部署前复核。
- **部署与域名**：Pages 当前 `https_enforced=false`，自定义域名本机可能误解析；需要核实 DNS、HTTPS 和新 API 子域名可达性。GitHub Pages 不提供动态 API，边缘函数部署和快照同步是额外运维工作。评审完成前不向 `main` 合并、push 或触发 Pages 发布。


---

## 实施附注（2026-11-28 实现时）

- **生产地址尚未开通**：`https://api.kaodian.94software.com`（§5 拟定）**未申请/配置 DNS、未部署边缘函数、没有任何东西在该地址运行**；本升级只在仓库内提供**可本地运行**的服务（`npm run serve-api` → `http://127.0.0.1:8787`，`--https` → 自签名 `https://127.0.0.1:8788`），OpenAPI 3.1 为 `server/openapi.json`，`/llms.txt` 同版本。**不申请 DNS、不部署 api.kaodian.94software.com。**
- **许可未核实**：BAMF 尚未明确整表转载许可；完整派生快照 `public/data/venues.v1.json` + 原始 XLSX `data/raw/bamf-2026-11-28/` 仅供功能分支/PR 评审；**未确认许可前不要合并**；**合并会发布到 kaodian.94software.com**。
- **不合并旧数据**：旧站 706 条 `public/data/venues.json` 保留但不并入；快照为 BAMF 2026-11-28 16 份官方 XLSX 共 **662** 条。
- 实现切片见本仓库提交：slice 1 数据 / slice 2 中文选点页 / slice 3 Agent 接口（在 `kaodian-upgrade-plan` 分支，PR 向 `main`，不合并、不推送 main/master、不触发 Pages）。
