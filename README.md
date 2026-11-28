# 德国入籍考点通（Kaodian v2）

中文优先的静态站点 + 本地可运行的 **HTTPS 风格 REST API**：按城市、邮编或地址 + 浏览器定位查找 **德国入籍考试（Einbürgerungstest / Leben in Deutschland）考点**，按直线距离（“约”）排序，给出机构官方联系方式与 BAMF 官方来源文件。

> **本站不是 BAMF**（德国联邦移民与难民局 Bundesamt für Migration und Flüchtlinge），**不办理考试报名**，不收报名资料、不接支付。考点与联系方式来自 BAMF 官方公开名单；**官方表没有考试日期/场次/报名 URL，本站不编造**；报名请向机构确认。报名与考试安排以各机构及外管局最新规定为准。

实施合同见 [docs/UPGRADE-PLAN.md](docs/UPGRADE-PLAN.md) 第 3–6 节。

## 许可（重要，未核实）

**BAMF 尚未明确授予这 16 份名单的整表转载/转换/自动更新/API 全量查询许可。** 本仓库的完整派生快照（`venues.v1.json`）+ 原始 XLSX **仅供功能分支与 Pull Request 评审**，**未获明确许可前不要合并**；**合并会发布到 kaodian.94software.com**。许可凭据与署名核实见 `docs/UPGRADE-PLAN.md` §2。坐标为派生数据：OpenStreetMap Nominatim；数据 © OpenStreetMap contributors，ODbL 1.0。

## 生产地址尚未开通

**生产 API 地址 `https://api.kaodian.94software.com` 尚未开通：未申请/配置 DNS，未部署任何边缘函数，没有任何东西在该地址运行。** 本仓库只提供**可本地运行**的服务：

```bash
npm run serve-api            # http://127.0.0.1:8787
npm run serve-api -- --https # https://127.0.0.1:8788（本地自签名开发证书，仅本地测试）
```

`GET /v1/venues/search`（契约见 `docs/UPGRADE-PLAN.md` §5 + `server/openapi.json`，OpenAPI 3.1）、`GET /openapi.json`、`GET /llms.txt`。**页面与 API 使用同一 `data_version`**（`public/data/venues.v1.json` + `manifest.json`）。测试为普通 HTTP 客户端，**不访问外网**。

## 本地开发

```bash
npm install
npm run dev          # Vite 静态页（本地页面地址见终端，通常 http://localhost:5173）
npm run build        # 产物 dist/
npm run preview
```

页面首屏：**城市、邮编或地址** + **使用我的位置**（仅在点击后请求定位权限）。有坐标按直线距离排序并标“约”；最远距离；州筛选（高级）；官方 BAMF 文件入口 + 电话/邮箱；**无报名假链接**。空输入 / 无结果 / 多义地址 / 定位失败 / 唯一结果 / 加载失败均有可操作状态。官方名单无考试日期，不按近期考试排序。

## 数据更新（slice 1）

从 BAMF 入籍页解析 **16 个州页面**，再从州页面取**当前 XLSX**（不写死 `v=` 版本号），严格校验 HTTP/XLSX/标题州名/表头（按列名不按列号）/重复行，保留 5 位邮编前导零与空值，**按源行追溯**（source_page_url/source_file_url/source_sheet/source_row/source_document_date/source_sha256/retrieved_at）。输出：

- `public/data/venues.v1.json` 版本化快照（schema v1；**不并入旧站 706 条**；基线 2026-11-28 = **662** 条；逐州 19,12,66,116,2,60,8,16,71,176,53,1,10,29,19,4）
- `public/data/manifest.json`（data_version + sha256 + 16 源 + 许可状态）
- `public/data/diff-report.json`（增删改、逐州、缺字段、重复地址、异常邮编）
- `public/data/geocode-manual-queue.json` + `data/geocode/` + `public/data/geocode/`（派生坐标缓存；OSM Nominatim 1 req/s + 署名；失败留空进人工队列，不改 BAMF 原址）
- `data/venue-evidence.json`（**按精确 `venue_id`** 保存的人工核验证据：来源 URL、原话、核验日期、网址归属说明；没有网址为 `null`。在线报名且在线缴费只允许 `verified`/`unknown`，`unknown` 不是“不支持”）
- `data/raw/bamf-2026-11-28/` 原始官方 XLSX + `sources.json`（仅评审）

```bash
pip install -r scripts/requirements.txt        # openpyxl
python3 scripts/update_data.py --retrieved-at 2026-11-28                         # 在线：BAMF + 缓存地理编码
python3 scripts/update_data.py --retrieved-at 2026-11-28 --no-geocode            # 在线不地理编码
# 离线重跑已提交批次（不访问外网）：
python3 scripts/update_data.py --retrieved-at 2026-11-28 --offline-dir data/raw/bamf-2026-11-28
```

**原子化 + 失败保留旧版**：任一下载失败、HTTP 非 200、非 XLSX、不可读工作簿、标题州名不符、**表头变化**、重复源行、异常行、少州、计数与基线不符（需 `--approve-counts`）、源日期回退 → **命令非零退出，不更新已有快照，不刷新 `retrieved_at`/`data_date`**。地理编码失败不让命令失败（坐标留空进人工队列）。取得许可前只支持人工触发，不做定时抓取。

### 已核验证据（2026-11-28 增量）

详见 [docs/venue-evidence-2026-11-28.md](docs/venue-evidence-2026-11-28.md)。只收录已打开原页核对过的证据，按精确 `venue_id` 挂载，不按名称/前缀扩散：

- 3 条 `provider_url`（机构网址，**不是**在线缴费）：Ansbach VHS、MV Volkshochschulverband、NW SPUTNIK。
- 1 条 `online_registration_payment=verified`：`ni-alpha-zentrum-e-v-37081-jonaplatz-6`（Alpha-Zentrum Göttingen，报名原话 + 缴费原话均保存）。
- 其余考点 `provider_url=null`、状态 `unknown`（页面显示“待核实”，**不写成不支持**）。
- 若标 `verified` 却缺少考试专用报名原话或缴费原话、证据引用不存在的 `venue_id`、或用通配符 id，**构建直接失败**；原子发布保证旧快照不被改成半新。

## Agent 接口（slice 3）

见 `public/llms.txt`（`/llms.txt`）。`GET /v1/venues/search`：`address` / `postal_code` / `lat`+`lon` 三选一；`from_date`+`to_date` 成对可选；`max_distance_km`；`limit`(1–50,默认10)；`online_registration_payment=verified`（在排序和 limit 之前过滤，只留已核验可在线报名并在线缴费；其他值 400；`unknown` 不混入）。日期**不过滤**：`date_constraint_applied=false`、`date_fit=unknown`、`warnings` 含 `EXAM_DATES_NOT_IN_SOURCE`。`official_registration_url` 仅在确认为官方报名页时填，否则 `null`；`provider_url` 仅在精确网址有核验证据时填。结果带 `online_registration_payment` 状态、报名/缴费证据 URL、原话与核验日期。`distance_km` 球面直线 km（“约”，非行车），无坐标排后，设最远距离时排除无坐标与超限并说明。400/409/422/503。OpenAPI 3.1 `server/openapi.json`。

## 测试

```bash
npm test
# = test:unit (Node) + test:api (HTTP) + test:data (Python unittest) + test:geocode
```

数据测试构造合成 XLSX 夹具，**不访问外网**；API 测试用普通 HTTP 客户端对本地服务，**不访问外网**。

## 旧数据（保留，不并入）

`public/data/venues.json` 为旧站 706 条整理文本，**不与 BAMF 快照合并**，页面不再使用。`scripts/parse_source.py` + `data/raw-source.txt` 保留用于旧数据再生，不再作为事实来源。

## GitHub Pages 部署（既有，不在本升级触发）

`.github/workflows/deploy.yml` 在推送 `main`/`master` 后构建并部署 Pages；本升级**不合并/不推送 main/master，不触发 Pages**。功能分支 + PR 评审；**未确认 BAMF 许可前不要合并**（合并会发布到 kaodian.94software.com）。
