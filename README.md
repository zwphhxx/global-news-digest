# 全球新闻动态 · Global News Digest

面向需要跟踪全球市场、政策和产业变化的读者。每小时筛选值得跟进的新进展，按重要程度组织中文报道。读者可以从每日重大事件进入专题，回看前几期的变化，并打开原始报道核对依据。

[阅读线上新闻](https://zwphhxx.github.io/global-news-digest/) · [重要资产价格](https://zwphhxx.github.io/global-news-digest/?view=assets) · [每小时编辑与发布任务](docs/scheduler.md)

## 本地体验

使用 Python 3.11 或更新版本，无需安装第三方依赖。运行以下命令，然后打开 http://localhost:8000 。

~~~sh
python3 backend/build.py
python3 -m http.server 8000 --bind 127.0.0.1 --directory dist
~~~

默认载入两期虚构的图书馆新闻，演示时钟固定在最后一期。先打开「每日重大事件」，查看同一专题如何合并两次进展，再进入详情或按日归档。线上站点展示真实报道。

行情面板在浏览器内独立运行。金银取 Standard Bullion 的经销商卖价，显示相对来源所列当日开盘基准的变动。比特币和以太坊取 Coinbase 最近成交价，显示滚动 24 小时变动。页面每 30 秒查询一次并显示来源时间。股指、外汇、原油和美债收益率由 TradingView 提供，各标的按来源的实时、延时或日终口径更新。

## 项目结构

| 层 | 入口 | 职责 |
| --- | --- | --- |
| 阅读界面 | frontend/index.html、styles.css、app.js | 原生 HTML、CSS 和 JavaScript。浏览器读取静态 JSON，完成时间筛选、历史搜索、专题聚合和详情导航 |
| 数据构建 | backend/build.py | 接收已编辑的整期 JSON，校验期号、时间、来源格式、分级数量和故事 ID，按时间生成静态归档 |
| 编辑与调度 | docs/scheduler.md | 记录线上 ChatGPT 周期任务的检索、分级、冻结、发布和回读步骤，提供可迁移的任务模板 |
| 自动检查 | .github/workflows/check.yml | 在推送和拉取请求上运行数据测试、样例构建、脚本语法及阅读流程测试 |

阅读端沿用线上版本拆分后的源码。Python 构建工具是为开源复现编写的实现。生产任务通过外部服务采集和编辑，再将当期文件提交至本仓库。公开仓库可以离线运行阅读和构建流程，复现自动采编需要另行配置具备联网检索及发布权限的执行环境。

## 接入自己的期次

每期一个 JSON 文件，字段见 examples/editions。把全部待发布期次放入同一个输入目录，再执行：

~~~sh
python3 backend/build.py --editions ./my-editions --out ./dist
~~~

同一期号的相同内容会合并，有冲突则构建失败。构建保留整期的附加字段，例如专题、正文、图表和词条。输出 news-data.json 使用 NEWS_MIRROR_V8。此入口接受带完整清单的 NEWS_V2，历史生产归档中缺少清单字段的早期记录仍可由前端直接读取。配图和编辑补充可通过前端支持的两个增补 JSON 文件提供，默认构建生成空列表，部署自有增补文件时应在构建后复制到 dist。

## 测试与部署

~~~sh
python3 -m unittest discover -s tests -v
node --check frontend/app.js
node tests/reader.cjs
~~~

演示站可将 backend/build.py 的 dist 输出发布到静态主机。使用自有内容时应显式指定期次目录。本仓库的 vercel.json 专用于正式阅读站的备用入口。

## 许可

仓库代码与自编演示数据采用 MIT 许可证。生产站引用的新闻、照片和截图由各权利人按各自条款提供。仓库只附带虚构样例。


## 阅读站部署与更新

合入 main 后，GitHub Actions 先运行回归测试，再检查公开新闻归档、最新期清单及该期引用的站内图片，全部通过后部署到 GitHub Pages。正文、图片和增补文件随同一次 Pages 部署上线，浏览器从同一站点读取。每小时任务只需提交 content/editions 下的当期文件及新增媒体。

### Vercel 备用入口

[备用阅读站](https://global-news-vercel.vercel.app/) 由 Vercel 在服务端读取 [GitHub Pages](https://zwphhxx.github.io/global-news-digest/) 的已发布文件。浏览器从备用域名加载正文、索引和站内图片。源站中断会影响备用入口，两个域名的浏览器收藏独立保存。

内容更新只需走原有 Pages 发布流程。每次正式发布后，Verify 的 Check Vercel reader 用构建时的 SHA-256 核对备用站版本清单、首页、事件、三栏索引、文章和抽样缩略图。检查失败时查看该作业日志，先排查源站、缓存及路由，勿重复交稿。备用站检查不影响 Pages 上线判定。

仅路由变更时需把 vercel.json 单独部署到现有 global-news-vercel 项目。先验证预览地址的根路径、reader-release.json 和 articles 下带尾斜杠的详情，再发布至生产。回退时将该项目切回上一份可用部署，仓库配置另行回退。请勿把演示 dist 作为正式内容发布。

报道页可收藏至「稍后读」，保存在当前设备的浏览器中。首页按重要性混排全球新闻、全球声音与全球公司，条数随有价值的新进展变化。统一搜索覆盖三个栏目。

阅读器优先展示有署名、许可且与报道直接相关的现场照或资料照。缺少合适实拍时可使用逐条制作的 AI 插画，头条、缩略图和详情会注明图片性质。无可用封面时仍可阅读正文。历史报告的更正由独立记录提供，保留冻结原稿、证据和修订时间。新采编的分节正文可使用 `sections: [{title, paragraphs}]`，旧期次继续使用原有字段。

## 追踪

首页头条下的「持续追踪」展示最近 24 小时有重要进展的专题。「追踪」支持按频道浏览、关注专题和查看更新，关联事件可展开比较不同报道。关注状态保存在当前浏览器，原专题与事件链接继续可用。详见[专题与事件契约](docs/tracking.md)。
