# 全球新闻动态 · Global News Digest

面向需要跟踪全球市场、政策和产业变化的读者。每小时筛选值得跟进的新进展，按重要程度组织中文报道。读者可以从每日重大事件进入专题，回看前几期的变化，并打开原始报道核对依据。

[阅读线上新闻](https://zwphhxx.github.io/global-news-digest/) · [每小时编辑与发布任务](docs/scheduler.md)

## 本地体验

使用 Python 3.11 或更新版本，无需安装第三方依赖。运行以下命令，然后打开 http://localhost:8000 。

~~~sh
python3 backend/build.py
python3 -m http.server 8000 --bind 127.0.0.1 --directory dist
~~~

默认载入两期虚构的图书馆新闻，演示时钟固定在最后一期。先打开「每日重大事件」，查看同一专题如何合并两次进展，再进入详情或按日归档。线上站点展示真实报道。

## 项目结构

| 层 | 入口 | 职责 |
| --- | --- | --- |
| 阅读界面 | frontend/index.html、styles.css、app.js | 原生 HTML、CSS 和 JavaScript。浏览器读取静态 JSON，完成时间筛选、历史搜索、专题聚合和详情导航 |
| 数据构建 | backend/build.py | 接收已编辑的整期 JSON，校验期号、时间、来源格式、分级数量和故事 ID，按时间生成静态归档 |
| 编辑与调度 | docs/scheduler.md | 记录线上 ChatGPT 周期任务的检索、分级、冻结、发布和回读步骤，提供可迁移的任务模板 |
| 自动检查 | .github/workflows/check.yml | 在推送和拉取请求上运行数据测试、样例构建、脚本语法及阅读流程测试 |

阅读端沿用线上版本拆分后的源码。Python 构建工具是为开源复现编写的实现。生产任务通过外部服务采集和编辑，再发布至 Vercel。公开仓库可以离线运行阅读和构建流程，复现自动采编需要另行配置具备联网检索及发布权限的执行环境。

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

将仓库导入独立 Vercel 项目即可按 vercel.json 构建样例站，也可将 dist 发布到静态主机。将自有内容接入部署时，构建命令应显式指定期次目录。线上正式站的发布由既有定时任务管理。

## 许可

仓库代码与自编演示数据采用 MIT 许可证。生产站引用的新闻、照片和截图由各权利人按各自条款提供。仓库只附带虚构样例。


## 阅读站部署与更新

合入 main 后，GitHub Actions 先运行回归测试，再检查公开新闻归档、最新期清单及该期引用的站内图片，全部通过后部署到 GitHub Pages。读者访问时直接读取 Vercel 的新闻数据和增补文件。界面更新无需复制历史档案，采编出刊无需重新发布界面。

「快讯」按北京时间展示来源的原文标题，单击打开出处。独立工作流每小时第 7、22、37、52 分钟检查 BBC World、NASA、美国联储 RSS，去重后保留最近 90 条。页面标明上次成功检查时间。GitHub 可能延后调度。某个来源暂不可用时保留此前条目，全部来源失败时保留上次成功结果。中文深度报道沿用每小时的采编任务。

## 个人阅读与分钟快讯

报道页可收藏至「稍后读」，保存在当前设备的浏览器中。打开快讯页后每分钟检查一次，有更新时显示数量，点击后载入，保留正在阅读的位置。

分钟采集器位于 wire-worker，使用 Cloudflare Cron 和 Durable Objects。三个来源分别使用 ETag 和 Last-Modified 条件请求，只保留最近 90 条去重标题。浏览器休眠不影响云端采集。配置步骤见 [采集器部署](wire-worker/README.md)。未配置分钟源时，页面使用 GitHub 定时快照，并展示真实检查时间。
