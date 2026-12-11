# 全球新闻动态本轮修复验收

## 开工基准

2026 年 12 月 11 日北京时间 13 时段核对。GitHub main 为 `4cee7796a133c8bb40487ca73885adb079d42118`，比 PR #34 的样本多两次内容发布。开放 PR 为零。正式站最近一期新闻是 `issue-20261211t0508z`，构建产物中的首页与新闻归档 SHA-256 均与公网读回一致。该提交的 [Verify](https://github.com/zwphhxx/global-news-digest/actions/runs/48718778018) 成功。基准 Python 单测 39 项、原阅读流程测试、正式构建均在独立检出执行。

原本机 main 仍在 `983cd7b`，保留未提交的 `frontend/styles.css` 及未跟踪的目录。修复使用独立检出，整合负责人串行提交至候选分支。后端负责公共契约、构建、发布核心与规则，前端负责首页、导航和阅读界面，独立审查角色只读复验。

| 问题 | 基准取证 | 文件 | 批次 | 定向检查 |
| --- | --- | --- | --- | --- |
| 中文专名错误、图片性质缺失、标题重复 | 声音旧稿两处错误，列表图注有未显示情形 | `content/voices`、`frontend/voices.js`、`frontend/app.js` | 1 | 对照原始查询、历史定位、可见图注 |
| 栏目直接显示、首页混排、跨栏目搜索 | #32–34 已有入口与内容覆盖。首页混排依赖异步数据，搜索分块 | `frontend/index.html`、`frontend/app.js` | 1、4 | 保留入口，复验动态数量、统一排序、延迟与失败 |
| 发布入口校验不同、内容身份及关联不统一 | 旧版新闻有缺 END 的历史稿。声音依赖段落序号。跨栏目缺统一契约 | `backend/cloud_publish.py`、`backend/build.py`、`backend/stage_edition.py`、`backend/prepare_reader.py` | 2 | 历史只读审计、构建两次比对、同事件与不同事件样本、所有入口拒绝同份坏稿 |
| 出刊回执和待发恢复 | 当前日志及 7 天恢复 artifact 不能独立承担长期恢复。各栏目工作流直接写 main | `.github/workflows`、`backend/cloud_publish.py`、`backend/publish_edition.py` | 3 | 冻结样例、并发、掉通知、提交后回执故障、缺图、部署故障 |
| 稳定单篇链接、收藏、阅读和返回 | 新闻可读单篇，声音与公司沿用整期和锚点收藏。冷启动先请求新闻，三类返回焦点不一致 | `frontend/app.js`、`frontend/voices.js`、`backend/prepare_reader.py` | 5 | 同内容多入口、旧 query/hash、旧收藏、直达请求与移动端 |
| 来源覆盖、编辑核对与任务指令 | 云端两任务启用，采编约束分散，结构校验与事实核验需分别记账 | `docs/scheduler.md`、声音与公司采编模块 | 6 | 原文数字和交易阶段、热榜观察与解释、未覆盖与无新增 |

独立 Chromium 基线在 320、390、430、768 和 1366 px 下无整页横向溢出。延迟声音和公司请求 1.25 秒后，首页 12 张卡顺序发生变化。读档图注样本缺少可见性质，单栏目读取失败未出现提示。所有旧链接仍可定位，旧声音和公司收藏均指向合集。

第一批 [Draft #35](https://github.com/zwphhxx/global-news-digest/pull/35) 已运行 [Verify](https://github.com/zwphhxx/global-news-digest/actions/runs/48720850224)。独立 Chromium 在 320、390、430、768、1366 px 复验更正、旧锚点、首节标题去重和可见图注，未发现整页横向溢出。

## 读者验收卡

从候选提交构建后，通过 GitHub Pages 使用的子路径验收。

```sh
python3 backend/prepare_reader.py
preview_root=$(mktemp -d)
ln -s "$PWD/reader-dist" "$preview_root/global-news-digest"
python3 -m http.server 8000 --bind 127.0.0.1 --directory "$preview_root"
```

在浏览器打开 `http://127.0.0.1:8000/global-news-digest/`。先以全新浏览器配置检查，再以保存过旧版收藏的配置复验。

| 场景 | 操作 | 通过标准 |
| --- | --- | --- |
| 更正与旧链接 | 打开 `?view=voices&voiceIssue=voices-20261211t03z#article-section-3` 与 `#article-section-4`，再打开该整期归档 | 能定位到原段落。专名与原始热搜词一致。可追溯记录保留原值、依据和修订时间。冻结稿与原报道日期未改 |
| 首页和封面 | 在慢速模拟下打开首页，等待三个栏目请求结束。分别检查头条、缩略图、详情，另拦截一张图 | 主要栏目直接显示，已呈现卡片不跳序。条数随入选内容变化。读者能辨认 AI 插画和资料图，图片失败时能继续阅读 |
| 同事件多视角 | 搜索「台积电」「2330」「CUMI」，逐条查看原文来源和相关内容 | 同一具体事件优先一个结果，新闻与公司报道分别可读。不同月份营收、同公司不同交易仍可区分 |
| 搜索、过滤与零结果 | 搜索后按栏目和日期筛选，进入新闻、声音、公司详情再返回。另搜索随机无匹配字串 | 搜索词、筛选、页次、滚动位置及焦点可恢复。零结果和搜索请求失败有不同提示 |
| 部分失败与迟到响应 | 拦截一个栏目数据请求，其他栏目成功时重试。切换页面后再放行先前请求 | 成功部分已显示。失败栏目可重试。迟到响应不会覆盖新页面。内容不存在与网络失败的反馈不同 |
| 链接、收藏和直达 | 分别从首页、搜索、收藏进入同一内容。通过旧新闻 query、合辑 query/hash、人为构造的有效旧收藏回访。另关闭 JavaScript 直达新链接 | URL 和浏览器标题指向同一内容。收藏只出现一次。旧合集收藏仍打开合集。直达页已有标题、主要正文及来源 |
| 不同屏幕 | 在 320、390、430、768 和桌面宽度打开带长标题、表格、词条与图注的详情，操作搜索和返回 | 页面无横向溢出，表格按阅读区滚动。历史样本 `?view=wire&issue=issue-20261202t053020z&story=ai-chip-budget` 应继续显示表格中的「至少300亿元」。词条说明可关闭，关键导航可点击。iPhone Safari 用真机单独签收 |
| 事实边界 | 对照台积电 2026 年 11 月披露、CUMI 合作披露、开普敦热榜样本 | 台积电披露口径为合并营收 5,619.07 亿新台币，环比下降 4.3%，同比增长 63.5%。CUMI 为拟投约 1.41 亿美元，项目仍取决于审批和补贴。热榜记录搜索关注，解释原因须有独立证据 |

事实样本依据为 [台积电原文](https://pr.tsmc.com/chinese/news/3361)、[CUMI 交易所公告](https://nsearchives.nseindia.in/corporate/CARBORUNIV_10122026193104_reg_30_sd.pdf)、[英飞凌声明](https://www.infineon.com/press-release/2026/infpr202612-040) 与 [南非地区热榜原查询](https://trends.google.com/trending?geo=ZA&q=weather+cape+town)。

## 调度与切换核对

| 调度 | 基准状态 | 切换动作 |
| --- | --- | --- |
| 全球新闻详细采编｜云端整点 | 已启用，Asia/Shanghai 整点 | 保留现有任务和时间，只同步契约、规则版本、冻结包交接、回执和防重复要求 |
| 全球新闻缺刊核查与补发｜云端20分 | 已启用，Asia/Shanghai 第 20 分钟 | 保留查漏职责与现有时间，先读取对应窗口的持久记录。可恢复冻结包时仅通知同一发布方 |
| Cloud news publisher | Active，每小时第 25 分钟按仓库开关补图，可手动 dispatch | 以已验收待发包和同一发布核心接管。切换前先验证接稿 Worker 路径和重扫能力 |
| Update Global Voices / Update Global Companies | Active。声音第 17、43 分钟，新闻提交触发缺期检查。公司第 32 分钟 | 采集继续。涉及这两个栏目的写入迁移必须各自验证产物、补图、增补和读回 |
| Verify | Active。主分支构建后部署 GitHub Pages | 切换前确认回读 SHA、历史入口和三类独立详情 |
| Cover batch acceptance | API 仍列为 active，现行 main 无对应工作流文件 | 留在基准记录，不恢复旧工作流 |

既有云端 GitHub 路径有一组生产样本。北京时间 12:05 的 [Cloud news publisher](https://github.com/zwphhxx/global-news-digest/actions/runs/48710631158) 发布了 `issue-20261211t0405z` 和首张封面，12:10 的 [补图运行](https://github.com/zwphhxx/global-news-digest/actions/runs/48711210029) 只追加两张图。Actions 记录无法归属到某个 ChatGPT 定时任务或 Worker 受理回执。13:08 新闻提交的稿件哈希与本机 outbox 对应稿一致。两项任务的启用状态和时刻已核对，独立逐轮采集回执及来源覆盖仍待实际接入验收。

旧整点与旧补发均暂停，历史调度只作追溯资料。候选 PR 阶段应保持在用任务和生产开关原状。连续观察起点为实际 Pages 部署与在用任务同步两者中较晚的时间。记录 48 个小时窗口的采集结果、补发、部署、公网回读、待图以及恢复动作。单独记录失败与漏跑，手动触发、模拟和回放不计入观察时长。


## 已执行的定向验证

- 新闻、声音和公司历史载荷经过同一构建，旧定位及每篇内容身份在两次构建中一致。台积电与 CUMI 各自保留两条独立视角，其他同公司事件保持独立。
- Chromium 在 320、390、430、768、1366 px 检查旧链接、跨栏目搜索、收藏、正文、来源、名词提示及历史表格。测试包括慢请求、HTTP 404、HTTP 503、筛选后浏览器返回、页内返回和写入收藏失败。桌面 WebKit 通过 390 px 移动仿真，iPhone Safari 真机待测。
- 在本地裸 Git 验证状态分支写入和新检出读回、快进写入及基准冲突。用同一冻结新闻样例走现有交稿和影子出刊，962 个静态文件逐字节一致。漏通知、重复交稿、缺图、部署失败和提交后回执失败经过定向演练。
- 在本地 Pages 子路径通过 HTTP 读回发布清单及 22 个文件，包括首页、搜索、三个栏目归档与三类独立详情样本。公网此轮候选尚未部署。
- 已核对在用调度和准备任务文字差异。Worker 受理原始回执、两个云端任务跨窗口覆盖实测、声音与公司独立补图接管、生产发布与 48 小时观察仍待完成。当前影子补图包支持新闻，声音与公司沿用各自已有补图通道。

## 候选与合并顺序

| 顺序 | Draft PR | 审查基准 | 读者或运行变化 |
| --- | --- | --- | --- |
| 1 | [#35 更正和图片性质](https://github.com/zwphhxx/global-news-digest/pull/35) | main | 两处历史更正、旧定位、图注 |
| 2 | [#36 公共验证与内容身份](https://github.com/zwphhxx/global-news-digest/pull/36) | #35 的 head | 历史兼容、统一契约、事件关联 |
| 3 | [#37 回执与影子出版](https://github.com/zwphhxx/global-news-digest/pull/37) | #36 的 head | 冻结包、按范围回执和恢复 |
| 4 | [#38 首页和搜索](https://github.com/zwphhxx/global-news-digest/pull/38) | #37 的 head | 稳定混排、跨栏目排序和故障反馈 |
| 5 | [#39 单篇阅读与收藏](https://github.com/zwphhxx/global-news-digest/pull/39) | #38 的 head | 独立链接、预渲染、移动阅读与返回 |
| 6 | [采编规则与验收](https://github.com/zwphhxx/global-news-digest/tree/codex/gnd-06-editorial-rules) | #39 的 head | 规则版本、事实证据、任务同步差异 |

整合前重查 main 为 `1f183fb6ffca3b787ac57a31de98cf5383519fd7`。与开工相比新增了 `issue-20261211t0525z`，已并入整合候选。正式 Pages 回读也返回该期，[现行生产 Verify](https://github.com/zwphhxx/global-news-digest/actions/runs/48720898524) 成功。

批准合入后，各 PR 使用保留祖先关系的 merge commit，按顺序将下一张 PR 的 base 改为 main。父分支在下游 PR 改好 base 前保留。每次合入前读取最新 main，查看共用文件和新增期次再执行 Verify。若 main 新增期次，重新验证候选产物。读者发布与唯一写入器接管分别验收。生产切换按 [调度说明](scheduler.md#切换顺序与恢复) 执行。
