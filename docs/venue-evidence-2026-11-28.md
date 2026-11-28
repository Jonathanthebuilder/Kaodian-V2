# 已核验机构网址与“可在线报名并在线缴费”证据（2026-11-28）

本增量只使用下列**已经打开原页核对过**的证据，不检索新机构、不编造网址或支持状态。
核验日期统一为 **2026-11-28**。原话按原样保存（`data/venue-evidence.json`）。

## 1. 三条“机构网址”（不是在线缴费）

| venue_id | 来源 URL | 原话（原样） | 说明 |
| --- | --- | --- | --- |
| `by-vhs-des-landkreises-ansbach-91522-crailsheimstr-1` | https://vhs-lkr-ansbach.de/Internetauftritt/cmx5f1a7d46b5201.html | `Volkshochschule des Landkreises Ansbach`；`Crailsheimstr. 1` | BY 表里的 `www.landratsamt-ansbach.de` **不直接展示**：该域名会跳转且 HTTPS 证书过期。本页名称与 `Crailsheimstr. 1, 91522 Ansbach` 和快照该行对得上（VHS 是 Volkshochschule 缩写）。只匹配这一条 Landkreis Ansbach，不套用到其他 Landratsamt。 |
| `mv-volkshochschulverband-mecklenburg-vorpommern-e-v-19061-berta-von-suttner-str-5` | https://www.vhs-verband-mv.de/impressum | `Diese Webseite wird betrieben vom: Volkshochschulverband Mecklenburg-Vorpommern e. V.` | 只匹配名称对得上的这一条；SN、TH 的 Volkshochschulverband 不会自动获得该网址。 |
| `nw-sputnik-integrations-und-uebersetzungsdienst-siued-40595-wolfgang-doering-str-4` | https://sputnik-garath.com/ | `SPUTNIK – Integrations- und Übersetzungsdienst (SIÜD) ist ein vom Bundesamt für Migration und Flüchtlinge zugelassener Träger` | 只匹配 NW 里这个 SPUTNIK 考点；不扩散到其他同名机构。 |

三条都只是 `provider_url`，`online_registration_payment` 保持 `unknown`：有机构官网 **不等于** 可在线报名或在线缴费。

## 2. 唯一“可在线报名并在线缴费：已核验”

| venue_id | 来源 URL | 报名原话 | 缴费原话 |
| --- | --- | --- | --- |
| `ni-alpha-zentrum-e-v-37081-jonaplatz-6` | https://www.alpha-zentrum.de/pr%C3%BCfungen/einb%C3%BCrgerungstest/anmeldung/ | `Eine Online-Anmeldung ist jederzeit über unser Online-Formular möglich` | `Bei der Online-Anmeldung zahlen Sie Prüfungsgebühr ebenfalls online` |

- 只有这个显式列出的 venue_id 是 `status: verified`。
- 不添加到其他 Alpha-Zentrum、inlingua 或同名机构。
- 该条的 `official_registration_url` 指向上述已核验报名页；`provider_url` 仍为 `null`（没有核验机构首页，就不渲染首页链接）。

## 数据规则

- 证据按 `venue_id` 精确存放：`data/venue-evidence.json`。不按名称、城市、前缀或模糊匹配扩散。
- 每条证据含：来源 URL、原话（`quotes` / `registration_quotes` / `payment_quotes`）、核验日期、网址为何属于该机构。
- 没有网址的考点 `provider_url = null`、`official_registration_url = null`。
- `online_registration_payment.status` 只有 `verified` 或 `unknown`；`unknown` **不是“不支持”**。
- 构建时，若某条 `verified` 缺少考试专用的报名原话（须含 `Anmeldung`）或缴费原话（须含 `online` + 缴费词），命令非零退出；原子发布保证已发布快照不会被改成半新。
- 证据里出现快照不存在的 `venue_id`、出现通配符式 id、未知状态夹带已验证 URL/原话，构建同样失败。

## 页面

- 只有 `provider_url` 有对应已核验证据时才显示“机构官网”链接。
- `verified` 显示 **“在线报名及缴费：已核验”**，并链到已核验报名页；其他显示 **“待核实”**。
- 筛选复选框文字：**“仅看已核验可在线报名并在线缴费”**。勾选后只列出 `verified`，`unknown` 不混入。
- 卡片“核对依据”可展开查看原话、核验日期与网址归属说明。

## 接口

`GET /v1/venues/search` 新增可选参数：

```
online_registration_payment=verified
```

- 在**排序和 limit 之前**过滤，只保留 `verified`。
- 其他值（包括 `unknown`、空值）→ `400 INVALID_ONLINE_REGISTRATION_PAYMENT`。
- 响应仍读取同一个 `CURRENT.json` 指针快照；每条结果带上：
  `provider_url`、`provider_url_verified_at`、`official_registration_url`、
  `online_registration_payment`、`registration_evidence_url`、`payment_evidence_url`、
  `registration_quotes`、`payment_quotes`、`online_registration_payment_verified_at`、
  `online_registration_payment_why_url_belongs`。
- `excluded.not_online_registration_payment` 报告被过滤掉的未知条数；`warnings` 含
  `ONLINE_REGISTRATION_PAYMENT_FILTER_APPLIED`。

示例（本地）：

```bash
curl 'http://127.0.0.1:8787/v1/venues/search?lat=52.52&lon=13.405&online_registration_payment=verified&limit=50'
```

过滤后返回 **1** 条：`ni-alpha-zentrum-e-v-37081-jonaplatz-6`。

## 本轮快照

- `data_version`: `v1-20261128-36877fa9`
- 662 条考点；3 条 `provider_url`；1 条 `online_registration_payment=verified`
- 除新增证据字段外，考点名称/地址/坐标/来源溯源与上一版一致（逐条字段比对通过）。

## 测试

```bash
npm test
npm run test:data
```

新增覆盖：

- 三条表内线索与三个已核验网址精确对应；没有网址的考点不显示链接（数据层为 `null`）。
- Alpha 正例能被过滤出来；未知项不出现在过滤结果里。
- 缺原话却标 `verified` 时构建失败，且已发布快照字节不变、指针不变。
- 标记显式列出 `venue_id`：同名 Alpha、inlingua、其他 Volkshochschulverband、其他 SPUTNIK 都不会获得证据。

> BAMF 整表转载许可仍未核实。合并会发布到 kaodian.94software.com；**许可未确认前不要合并**。
