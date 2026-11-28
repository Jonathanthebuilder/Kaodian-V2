# 实施报告 — 德国入籍考点站升级（kaodian-upgrade-plan）

合同：`docs/UPGRADE-PLAN.md` 第 3–6 节。分支 `kaodian-upgrade-plan`，PR → main（**不合并**）。不推送 main/master，不触发 GitHub Pages。生产 API **未开通**。

## 三片 + 计划提交（各一提交）

0. `297a4cc` 先提交 docs/UPGRADE-PLAN.md
1. `0256f89` **slice 1 数据**（BAMF 16 州 XLSX → venues.v1.json + manifest + 差异报告 + 溯源 + 派生坐标）
2. `8a086cd` **slice 2 中文选点页**（城市/邮编/地址 + 定位，直线距离“约”，官方联系，无报名假链接，全状态）
3. `e2fb4e5` **slice 3 Agent 接口**（本地 HTTPS 风格 HTTP + GET /v1/venues/search + OpenAPI 3.1 + /llms.txt）
4. `a8a06a2` README + 许可/未开通 + 数据更新说明
5. `d5600b4`/`7db3f23` 源主机名规范化 + 原始 XLSX 延迟原子写入

## 逐州条数（2026-11-28 官方批次重跑；data_version v1-20261128-d2f68f9a；合计 662）

| 州 | 条数 | 州 | 条数 |
|---|---:|---|---:|
| BB 勃兰登堡 | 19 | NI 下萨克森 | 71 |
| BE 柏林 | 12 | NW 北莱茵-威斯特法伦 | 176 |
| BW 巴登-符腾堡 | 66 | RP 莱茵兰-普法尔茨 | 53 |
| BY 巴伐利亚 | 116 | SH 石勒苏益格-荷尔斯泰因 | 1 |
| HB 不来梅 | 2 | SL 萨尔 | 10 |
| HE 黑森 | 60 | SN 萨克森 | 29 |
| HH 汉堡 | 8 | ST 萨克森-安哈尔特 | 19 |
| MV 梅克伦堡-前波美拉尼亚 | 16 | TH 图林根 | 4 |

19,12,66,116,2,60,8,16,71,176,53,1,10,29,19,4 = **662**（不并入旧站 706）。16 源 XLSX + sources.json 于 `data/raw/bamf-2026-11-28/`；原始 5 位邮编前导零保留；RP 1 条空邮编→null；电话缺 37、邮箱缺 15（12 空 + 3 网址在 E-Mail 单元格，未当邮箱/报名/官网）；SN Bitterfeld/Wolfen 标记人工核查不移州；NW Olpe 重复两行保留 + 手工 id；654/662 有派生坐标，8 无→排后 + 人工队列 `public/data/geocode-manual-queue.json`；无编造考试日期/报名 URL。

## 测试命令与结果

```bash
npm test          # = test:unit + test:api + test:data + test:geocode
npm run build
```

- `node --test server/tests/search.test.mjs` → **17 pass / 0 fail**
- `node --test server/tests/http.test.mjs` → **14 pass / 0 fail**（普通 HTTP 客户端，离线，含 400/409/422/503、日期、距离、OpenAPI、/llms.txt、data_version）
- `python3 -m unittest discover -s scripts/tests -p test_*.py` → **35 tests OK**（合成 XLSX 夹具离线；下载失败/表头变化非零 + 快照/日期不变；邮编前导零；溯源；碰撞；计数基线；差异）
- `node --test src/geocode.test.ts` → **9 pass / 0 fail**
- `npm run build`（tsc + vite）→ 成功
- OpenAPI 3.1 规范校验 + 响应对 schema 校验 → 通过；`@redocly/cli` 仅额外 lint 提示；`npx impeccable detect` → 0 反模式（sandbox 字体回退提示除外）；浏览器实测渲染 + 搜索 10781
- GitHub Actions **Tests**（PR #1）→ 两个运行均 **pass**

## 本地页面地址

- `npm run dev` → **http://localhost:5173**
- `npm run build && npm run preview` → **http://localhost:4173**

## 本地接口示例

```bash
npm run serve-api            # http://127.0.0.1:8787   (npm run serve-api -- --https → https://127.0.0.1:8788 自签名)
curl 'http://127.0.0.1:8787/v1/venues/search?postal_code=10781&max_distance_km=10&from_date=2027-01-01&to_date=2027-01-31&limit=1'
curl 'http://127.0.0.1:8787/v1/venues/search?address=Berlin&limit=3'
curl 'http://127.0.0.1:8787/v1/venues/search?lat=52.52&lon=13.405&limit=3'
curl http://127.0.0.1:8787/openapi.json
curl http://127.0.0.1:8787/llms.txt
```

`GET /v1/venues/search`：address/postal_code/lat+lon 三选一；from_date+to_date 成对可选→不过滤 `date_constraint_applied=false`,`date_fit=unknown`,`warnings` 含 `EXAM_DATES_NOT_IN_SOURCE`；max_distance_km；limit 1–50 默认 10；排序 distance asc + id；无坐标排后、设最远距离排除并说明；official_registration_url→null；source_url→确切 XLSX；data_version 与页面+manifest 一致；400/409/422/503；CORS *；OpenAPI 3.1 `server/openapi.json`；`/llms.txt`。本站非 BAMF 不办理报名。

## Pull Request

**https://github.com/Jonathanthebuilder/Kaodian-V2/pull/1** （kaodian-upgrade-plan → main，mergeable，**不合并**）。PR 正文写明：**未确认许可前不要合并；合并会发布到 kaodian.94software.com**。

## 没做完 / 风险

- **BAMF 许可未核实**（`license_status=unverified`）：未确认整表转载/转换/自动更新/API 全量查询许可；完整派生快照 + 原始 XLSX 仅供 PR 评审；**未向 BAMF 索取书面依据**；未做定时抓取；**未合并/发布**。
- **生产 API 未开通**：`https://api.kaodian.94software.com` 未申请/配置 DNS、未部署边缘函数、没有任何东西在该地址运行；仅本地 `npm run serve-api`；**未触发 Pages**。README + 计划附注已写明。
- **official_registration_url / provider_url 全为 null**：BAMF 表无报名页、无标记为报名入口的链接；未逐条核验机构官网；不从邮箱域名猜 URL；无报名假链接。E-Mail 单元格网址（BY/MV/NW）保留 raw 不当邮箱/报名/官网。
- **无考试日期**：官方表无日期/场次/余额；不做“按近期考试”；日期仅提示；API `date_constraint_applied=false`。
- **地理编码**：OSM Nominatim（1 req/s + 署名 + 缓存）；8 条失败→空 + 人工队列；未自建托管/生产地理编码；地址歧义/邮编空 PLZ 等提示；原 BAMF 地址不改；距离“约”直线非行车。
- **孤立异常**：NW Olpe 重复手工 id；SN Bitterfeld/Wolfen 不移州仅标记；`retrieved_at` 失败不刷新；旧站 706 保留不并入；MCP 未实现（契约允许后续薄封装 `search_venues`）。
- GitHub Pages 本身 `https_enforced=false`/DNS 等原有运维项不变；本升级不触发。

## Codex 评审修复（不合并，仅修两处，不改无关文件）

- **原子发布**：`scripts/bamf_snapshot.atomic_publish_group` 将快照+manifest+差异报告+人工队列（+原始 XLSX）改为同时成功或同时保持旧版：先写 temp 再 rename；任一步失败回滚——已发布快照、旧 manifest `data_version`/`retrieved_at`、其余输出字节不变，不留半新半旧，不留 temp/bak，不刷新 `retrieved_at`/`data_date`。`update_data.REPLACE` 可注入。提交 `aa7fa15`。**可失败测试** `scripts/tests/test_atomic_publish.py`：模拟写 manifest 失败→rc≠0，旧快照/旧 manifest `data_version`+`retrieved_at` 不变、无半新半旧、无 temp。
- **街道不当邮编中心**：`src/geocode.ts` 不再从整段地址抽 5 位邮编当中心。邮编中心只用于**纯邮编**或用户明确选城市/邮编；含街道输入要么已知考点/地理编码 + **街道名匹配**→已核验，要么 `ambiguous`/`unverified`（新增 kind）提示改用纯邮编/城市/定位；不静默变邮编中心。`src/main.ts` 处理 `unverified`。提交 `21e271a`。**可失败测试**：`Barbarossaplatz 5` vs `Wrong Street 999, 10781 Berlin` 不得返回同一已核验街道坐标、虚构街道不得变邮编中心、纯邮编仍走中心。
- 重跑 `npm test`（17+14+**39**+**11**=**81** 全过）+ `python3 -m unittest discover -s scripts/tests`（**39** OK）+ `npm run build` + GitHub Actions **Tests** 两绿。推 `kaodian-upgrade-plan`；**不合并、不推 main/master、不触发 Pages**；**BAMF 许可仍未核实，PR 正文继续写明未确认前不要合并**。未改无关文件。
