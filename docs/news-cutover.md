# 全球新闻降本验收

生产降频前，使用 `python3 -m backend.news_cutover <验收记录.json>` 核对首次切换条件。输入应引用正式站、Actions 和重大事件独立核实回执。程序只做判断，不修改定时任务或发布任何内容。

- `hours` 记录连续 24 小时。每项保存带时区的 `hour`、`coverageVerified` 和根据实际信号与回放推导的 `projectedWebhookRuns`。没跑、没信号和已核实无增量分别记录。两类任务使用各自回执，同一候选跨小时出现不能重复算成新的实际转审。
- `independentReview` 保存 `evidenceUrl`、`knownS`、`publishedOrIndependentlyResolvedS` 和 `unresolvedHighRisk`。对实际 S 级事件用独立来源交叉核实。缺独立复核记录时，模型自评不能补齐这些字段。
- `editorialQuality` 保存独立抽查的 `evidenceUrl` 和未解决的重大事实错误、金额错误、来源独立性问题、频道和地区缺口、无法解释的采编窗口及必配图片失败，字段依次为 `materialFactErrors`、`amountErrors`、`sourceIndependenceFailures`、`channelAndRegionalGaps`、`unexplainedEditorialWindows`、`requiredImageFailures`。核实无新增新闻的窗口可以通过。
- `publication` 使用巡检回执中的 `duplicateStoryIds`、`overlappingWindows`、`conflictingIssues` 和 `awaitingPublic`。验收窗口的正式站须回读成功，缺图另行登记，旧窗口按原期号补查。
- `openaiTextTokens` 汇总同一窗口的实际 OpenAI 文本和检索 Token。图像生成、图审、Kimi API 和 ChatGPT 账号额度单独统计。`measuredChatgptQuotaRatio` 只填有同口径实测基线的比例；任务次数和运行时长仅作工作量参考。
- `rollbackVerified` 记录回退是否演练。切换后填写 `verifiedGrayHours`，满 48 小时且完成第 7 天复查，才可填写 `day7Reviewed`。

保持重大新闻 Webhook 和原 `#80` 数字批次协议。ChatGPT 重点采编于北京时间 07:00、16:00、23:00 运行。07:00 回查 72 小时重大遗漏，其余两轮从可信回执截止补查增量和未结缺口，继续每周回看重大事件。回执缺失时按实际缺口扩大回查。若确认降频造成遗漏或积压，恢复原北京时间 03:00、07:00、10:00、13:00、16:00、19:00、22:00 排程。

`GND_MAJOR_FILTER_ENABLED` 默认关闭。只有主流程达到覆盖、事件质量和发布门槛，且实际回放预计 Webhook 每天不超过 8 次时才启用筛选。出现漏报、错误免转审或持续积压时，关闭筛选并查原批次与受理记录。

P10 后 `GND_A_EDITORIAL_ENABLED` 留空或 true 启用，false 回退。只覆盖低风险科学和技术 A 级稿，需要一手原文、独立报道、两份逐字证据和第二轮审稿。先跑 GND feature replay，分别记录近期真实转审批次和固定的历史来源样本。上线前独立复核证据和站点详情。试点稿与普通稿共用云发布校验，遇证据不足或发布占用保留原转审。模型初稿、已冻结和已在正式站上线分别记录。

影子期普通观察和实际转审各自每小时最多核验一次。实际转审使用标记 `reviewDispatch` 且与信号同一 Actions 运行的回执；同小时观察回执不能充当该批证据。

Kimi 每次执行的可选调用上限由 `GND_KIMI_LIMIT_OBSERVE`、`GND_KIMI_LIMIT_ORDINARY`、`GND_KIMI_LIMIT_COMPANIES`、`GND_KIMI_LIMIT_VOICES` 和 `GND_KIMI_LIMIT_COVERS` 控制。各变量留空时沿用既有次数限制。先看真实采编成功率和阶段用量再设上限。新稿与历史补图的上限分别由 `GND_MAX_NEW_IMAGES` 与 `GND_MAX_IMAGES` 管理。`model-usage` 工件保存实际 API 计数和来源工作流；没有提供计量的响应保留空值。

### Compact handoff

Read batches/<numeric-run-id>.json from the validated gnd-major-review branch.
The rolling seen ledger remains in major-review.json. compare and checkByIndex
use zero-based lead indices and are optional search hints only. Check each
source independently. Missing hints never mean absence of risk. GND_BRIEF
reports byte counts, not subscription tokens. The editorial-gaps artifact
includes brief.json alongside gaps.json. Neither proves complete coverage.
Rollback by reverting this change. Existing and compact archives both retain
test, batch and leads. No routing flag or webhook migration is needed.

### Nonurgent review batching

Hourly Kimi dispatch triage may explicitly identify a nonurgent A item using D.
This is a scheduling hint only. The editorial grade stays A. A batch waits only
if every remaining lead carries the fresh hint, none is revised or protected,
and there are fewer than 20 leads. The next urgent batch flushes the entire
queue immediately. Otherwise flush on the first hourly dispatch at least three
hours after the oldest enqueue, even when there are no new leads. Scheduling
delays can extend the wait. No daily cap applies.

The data-only gnd-review-buffer ref stores pending.json. Subtract IDs already
committed in major-review.json before interpreting it. No queue-only write
touches #80. Inspect GND_BUFFER counts and compare delivered IDs with signals
and editorial acknowledgements. A failed state write retains immediate dispatch.
Set GND_REVIEW_BUFFER_DISABLED=true to restore normal grades and drain the
queue at the next dispatch. Confirm all IDs accounted for before reverting.
The separate routine exemption and A auto-publication flags remain unchanged.

### P8–P10: published fact index, second triage and A desk

P8 reconstructs a 72-hour event/fact index from immutable editions, including
story, event identity, sources, evidence, updates and fact fingerprints.
Only records with identical publicly readable facts may justify a duplicate
exemption. Sent candidates are not considered published. Revised metadata
and newly promoted S leads bypass the old URL/title suppression.

P9 uses at most two bounded Kimi calls per dispatch for comparison and
independent second-pass audit, based on extracted original articles (no
truncated excerpts for exemptions). A/B/C ordinary publishing and hourly
capture are unchanged. A preliminary S can be exempted only for explicit
routine format or a confirmed repeat of an independently sourced published S,
with no urgent/risk indicators, revisions, new numerals or conflicting facts.
Missing evidence, incomplete review, or disagreement refers as before.
The event-review and model-usage artifacts record decisions and actual usage.
Set GND_EVENT_REVIEW_SHADOW_ONLY=true for observation without routing;
GND_EVENT_REVIEW_DISABLED=true disables the comparison. Clear either for its
normal mode. Read the original archived batch and verified event index on audit.

P10 expands the science/technology source pool and allows either side of a
dual-source pair to carry A, excluding S and revisions. Complete source
extraction, two original quotes, numerical check and second review remain
mandatory. A validated feature can form its own issue without waiting for B/C.
Only background editorial passes consider this lane; prior referred leads
are excluded, and an unavailable review ledger disables feature publishing.
GND_A_EDITORIAL_ENABLED=false disables the lane (revert to true to enable).
All submissions use the frozen NEWS_V2 window, existing publication workflow
and main-state conflict check. A manuscript without publication is not
considered an independently resolved story.

The GND P8-P10 replay workflow is read-only, uses genuine historical batches
and records actual Kimi usage. Test and replay runs never signal #80.

If a scheduled early-hour background pass has no feed pair, it may make one
bounded Kimi web search for an exact first-party article to corroborate a
nonurgent science/tech A lead. Only completed search-source URLs on the
explicit allowlist and unambiguous original publication metadata within
16 hours qualify. The same two-source draft and audit gate applies; found
URLs or dates alone never qualify. The search fallback is opt-in via GND_FEATURE_DISCOVERY_ENABLED=true. The initial replay did not return a completed usable search-source set; keep it off until that path is verified.

The separate data-only gnd-event-review-state ref retains up to 500 approved
decisions for 24 hours. Reuse requires an identical lead including grade and
revision, identical newly fetched original-body digest, lack of risk flags,
and for duplicate decisions the same publicly verified archived fact digest.
No article text is stored there. Missing or malformed state causes a fresh
review; shadow runs never write this state.

### P11: incremental focus coalescing

Starting 16 December Beijing time, the 16:00 and 23:00 incremental focus
slots are included in the next regular numeric #80 dispatch. The same
packet carries unresolved major leads and a GND_FOCUS_V1 focus request.
If no major leads are ready, one focus-only packet is permitted. A focus
request drains any buffered nonurgent leads into the same signal. The
rolling focusSlots ledger is part of the atomic batch commit. A focus-only
packet is valid with an empty leads array and test=false. The backup workflow
checks at :28 and :58 in both slots, with the same concurrency group and
PR contract. It sends only a still-missing slot, never a new signal for
an already committed slot, and works even without a fresh inbox. The
next regular dispatch catches missed slots until the 07:00 independent
72-hour check. An unsignalled committed batch is an anomaly, not automatic
permission to re-submit. Reconciliation and P12 report it.

Feed availability and metadata do not prove independent coverage. Mainland
policy, finance and public safety remain explicit gaps. No fully independent
same-window coverage receipt exists yet, so the gate conservatively requests
these incremental reviews and combines them with the major review when
possible. A quiet slot still needs one independent gap check. Do not silently
skip a slot solely because fewer candidates remain. After deployed route
verification, keep only 07:00 as the ChatGPT scheduled task. Keep #80
enabled and teach the existing major task to handle focus packets.
Rollback together: restore 07:00/16:00/23:00 in ChatGPT, set
GND_FOCUS_DISABLED=true (or revert P11) and retain all existing batches.
The 07:00 independent sweep and ordinary hourly publishing never change.

### P12: 72-hour measurement

Initial fixed measurement window: Beijing 2026-12-16 01:00 through
2026-12-19 01:00 (exclusive). GND 72-hour acceptance collects production
Actions receipts, bot comments with exact numeric batches, observed
provider usage and frozen/public issue comparisons every three hours.
Artifacts are retained for 90 days. Closed hours and successful dispatch
inboxes are separate from independently verified editorial coverage.
Missing artifacts, unknown usage, failed reads and unobserved task receipts
are not zero. OpenAI text, image generation and image analysis are separate;
ChatGPT membership usage and actual task completion remain unmeasured by
GitHub. The initial window is fixed; once complete the remaining scheduled runs retain
the same final window for review, disable GND_ACCEPTANCE_DISABLED=true
when the reporting is no longer needed. Manual review of known S events,
editorial quality, independent source coverage, image completeness and
account quota remains required before claiming acceptance.

### Kimi major-verification cutover

The 07:00 independent review is unchanged. The Reading and focus-batch producers
still persist the existing queue, but do not post PR #80 comments. Kimi major
verification reads new packets and the three known cutover backlog packets, uses
the existing domestic `k3.1-pro` credential and calls the model only for due
work. It records per-packet dispositions in `gnd-kimi-major-receipts:kimi-receipts/`.
The 16:00 and 23:00 sweeps search for fresh leads in three regional groups;
search completion is not evidence of complete global coverage.

No material is accepted from search snippets. A dated original on the official
allowlist, distinct published independent reporting, verbatim evidence and a
second approval are necessary. Unsupported or conflicting reports stay held,
with bounded retries; after the retry cap they still need review. Approved
editions enter the normal cloud publisher and cover checks. A submitted edition
is not marked published until both the frozen archive and Pages agree. Unsafe
source URLs, same-body copies, unseen numbers and conflicting archive windows
are rejected. Queue receipts and per-run usage artifacts distinguish model usage,
attempted and corroborated leads, retry status and actual public publication.
A held lead is never downgraded automatically to ordinary publication.

### 突发事件双媒体复核

优先采用官方原文和独立报道。缺少可读官方原文时，仅对自然灾害、停电、交通和供应中断等现场可观察事实开放双媒体复核。原始线索须在受信媒体名单中，两篇正文必须来自不同编辑部，发布时间相差不超过 24 小时。排除通讯社转载、高度重合正文、共用引文或单一声明。两段逐字证据和第二轮逐项审稿均通过后，在摘要中列明两家来源。来源不明或有矛盾时保留待核。

该路径不接受修订稿、预测、政策、财报、法律结论、伤亡、具体数字、责任归属、医疗或安全建议。此类报道仍需相应的一手证据。日志 GND_DUAL_MEDIA candidate 和 approved 分别记录候选及通过审稿，不能代替发布及公网回读回执。运行仍受原有模型调用预算、重试及单次交稿限制。

### P18–P24 恢复采编

普通采编先核对已转审记录和已刊来源，再从近十二小时的候选里选取最多十二份材料，每批最多五条，逐稿检查证据及复核结果。保留历史窗口，跨窗补报单独标记。未通过审核的稿件不发布。

重大队列按原始披露 T0、可信媒体 T1、其他已知媒体 T2、其余线索 T3 登记。只有低风险 T0/T1 可以走署名原文复核，需逐字证据和独立第二轮审核。S 级、实质修订及高风险事项继续严格核查。评论候选供全球声音选题，不自动刊发。归档不删除原批次，重复记录指向原批次。每轮优先核查紧急事项，同时保留普通补报机会。事件更新沿用已有专题，指向前稿，原稿不改写。

查看 kimi-major-queue 工件中的 routes、tiers、coverageByFeed、delaysSeconds 和未解决原因。分来源统计仅反映队列，不能证明全部地区已覆盖。超过两小时没有新冻结稿、积压超过二十条或存在人工核查项时，在 Actions 发出警告。按运行和尝试编号汇总 GND_USAGE，未计量调用单列，公网发布以 GND_CLOUD_READBACK 及归档一致为准。
