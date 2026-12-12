# 全球新闻动态 · 阅读与发布改造

本地开发分支为 `codex/gnd-scale-reader-20261212`，基线为移动阅读 3.0 合并提交 `0d99118`。仅改动代码、工作流、测试和说明。后续主线的内容提交应完整保留。

## 发布包及回退

1. 兼容版由 `backend/prepare_reader.py --thumbnails` 构建。继续使用既有 Pages 路径，保留原有图片、冻结归档、三栏完整搜索文件和按期链接。新入库的合适照片经压缩后再计算文件哈希，AI 插画直接使用质量 78 的 WebP。列表用 320 像素小图，首页另有 480 像素候选。最近 48 期声音、公司和近期新闻优先生成缩略图。旧图与搜索兼容文件会继续占用空间。
2. 压缩版由 `backend/compact_reader.py` 输出至全新目录。仅处理已识别的资料照片，跳过截图、展品及图表引用。PNG 使用逐像素验证的无损编码。生成的 `media-aliases.json` 记录旧文件名和新文件名。原件留在原站与源仓库。别把压缩版直接覆盖到旧站，需先在独立域名验证，或为旧图片路径部署别名转发，并验证所有面向发布者的原始 JSON 与哈希核对流程。
3. 分离版从已验证快照导出。独立存储的 images 目录提供公开图片，正文、HTML 和索引通过内容哈希定位相应资源。只有图片前缀需要公开读取。不要暴露存储凭据。现有 Pages 仍按完整包发布，Vercel 仍会回源。独立存储、备用站和路由切换需另行配置。未通过源站断开演练前，不能把现有两个入口算作独立容灾。
4. 恢复时按版本 ID 导出至新目录，核对校验和与旧链接，切回上个验证通过的站点。快照发布仅新增对象，不删除旧对象。没有配置存储桶时，备份工作流跳过。

## 构建与验证

在干净检出目录中用 Python 3.12、Pillow 12.2.0 和 Node 22 运行。每次测试使用新的输出目录，避免旧文件污染统计。

```sh
python3 -m unittest discover -s tests -v
python3 backend/build.py
node tests/reader.cjs
python3 backend/prepare_reader.py --thumbnails
node tests/reader-scale.cjs
work=$(mktemp -d)
python3 backend/compact_reader.py reader-dist "$work/compact"
node tests/reader-scale.cjs "$work/compact"
python3 backend/reader_store.py --store "$work/objects" --publish "$work/compact" > "$work/snapshot.json"
version=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["version"])' "$work/snapshot.json")
python3 backend/reader_store.py --store "$work/objects" --publish "$work/compact" --previous "$version"
python3 backend/reader_store.py --store "$work/objects" --restore "$version" --out "$work/restored"
diff -qr "$work/compact" "$work/restored"
```

对象存储适配器支持本地目录及 S3 兼容接口。远端使用 `--bucket` 和可选的 HTTPS `--endpoint` 替换本地 `--store`。导出时增加 `--cdn` 和经过验证的图片存储根 URL，地址不要加尾斜杠或 images 子目录。分离版必须与对应的图片对象一起验收。

每天北京时间 03:40 的备用快照任务仅在主线配置了仓库变量 `GND_READER_BUCKET` 后启用。可配置 `GND_READER_ENDPOINT` 与 `GND_READER_REGION`，凭据使用 `GND_READER_ACCESS_KEY` 和 `GND_READER_SECRET_KEY` 两项仓库密钥。存储接口要支持条件写入。首次完整备份，后续复用上一版已验证清单，只上传变化文件，每轮完整恢复并比对。缓存丢失时重新核验已有对象。备份有存储、读写及流量成本，启用前核对配额。默认备份的是兼容版，可按需从完整副本另行生成压缩版。

## 验收结果

12 月 12 日内容样本包含 817 条，原站 92.00 MB。兼容版增加缩略图、分片和快速列表后 96.23 MB，压缩版转换 155 个文件后 82.94 MB，图片分离后阅读器 17.19 MB，独立图片仍需另计。以上为本地文件字节总和，不代表网络下载量或仓库历史大小。主线继续发稿时数据会变化。

- 三栏搜索按北京时间的来源日期分月，每片至多 160 条。日期缺失时依次使用收录时间与窗口时间。限定日期只请求相交分片，全库查询每批至多并行三片，仍需读完整个匹配范围。旧版整栏索引保留。8,200 条模拟记录跨月校验无丢失。
- 声音和公司默认只加载 12 期及总数，归档、翻页、收藏和旧链接继续使用完整数据。声音首屏数据从约 298 KB 降到 94 KB。已有整期入口保持可用。
- 首页按事件去重，将同一进展的追踪链接放到对应标题旁。对型号明显冲突、工业事故搭配无关地标做拦截。图片规则无法替代人工判断。公司程序状态仅从原摘要中提取明确限定语。
- 在同一浏览器关注并打开专题后，下一次查看按稳定的进展标识列出新增项。已有旧版关注记录首次打开时建立基线。仅新增同一事件的报道视角不会增加进展数。两个域名的收藏与阅读记录依然分开。
- 本地使用 Pillow 12.3.0 和 Node 26 通过 83 项 Python 测试、旧版阅读流程和新版离线数据联调。验证了重复提交不增加对象、损坏时拒绝恢复、压缩站与分离站图片引用无缺失、按版本恢复逐文件一致。正式 CI 的依赖版本、S3 实际读写、手机与桌面浏览器排版、线上回读及断源演练仍待验证。

## 发布前检查

1. 在 320、390、430、768 和 1366 像素宽度下检查标题、长数字、深色模式、工具栏、列表图与无图退化。进入文章后返回，检查原筛选与滚动位置。
2. 检查声音和公司第一页、第二页、单期、收藏、来源链接以及历史文章页，确认程序限定语不被截断。核对跟踪专题的首次打开、重复打开及新增进展。
3. 检查容量告警。主线缓存保留最近七天的日样本，总量到 300 MB 或按增长估算不足 30 天时发出工作流警告。核心文件及分片进行两端回读，手动触发 Verify 时额外校验完整历史文件。
4. 先发布兼容版。新入口切换前保留原站，确认原媒体地址和发布回执都正常。若备用域名出错，立即切回已验证的站点。代码回退使用独立反向提交，勿回滚同期新增的新闻。

## 正式图片站与瘦身发布（2026-12-12）

以下是正式站当前使用的流程。上文的兼容包仍用于完整备份和恢复。

- 图片仓库 zwphhxx/global-news-media 每小时第 23、53 分钟读取主站的 media-index.json，校验每张图片并增量保存。实际运行时间受 GitHub 调度影响。手动运行 Mirror published media 并勾选 check_all 可逐张回读。
- 主站变量 GND_IMAGE_ORIGIN 为 https://zwphhxx.github.io/global-news-media 。主线用 backend/prepare_reader.py --pages pages-dist 构建。reader-dist 仍包含全部本地媒体。pages-dist 仅保留未匹配的媒体。清单和样本读取失败时保留全部图片。media-status.json 记录迁移数量、等待同步数量和排除的字节数。capacity.json 统计实际发布内容，不含两份统计及校验文件自身。
- 新图先随主站发布，图片站同步后，下次主站构建才能排除该图。文章预渲染时按清单选择地址。冻结 JSON 的 /media/ 为逻辑路径，新闻与公司发布者按内容哈希校验主站或图片站。缩略图哈希来自清单。
- Vercel 的 /media/ 转发到图片站，/pending/media/ 转发到主站。若更换 Vercel 部署，应同步根目录 vercel.json。GitHub Pages 旧图直链通过 404.html 在浏览器跳转，外部嵌图及不执行脚本的客户端应改用图片站。两站仍依赖 GitHub。
- 回退时移除 GND_IMAGE_ORIGIN 并在主线重新运行 Verify。确认 media-status.json 的 external 为零，检查主站旧图可用，再视需要恢复原 Vercel 路由。勿先删除图片站。历史图片下架需同时处理两仓及其缓存。日常发稿不清理 Git 历史。

## 2026-12-12 发稿、归档与恢复

- 新图片先用 GitHub Release 暂存。文件名必须等于内容 SHA-256 加扩展名，按哈希前两位选择暂存标签。确认公网字节一致后只提交 content/media-refs 引用。图片站完成同步后优先从那里恢复。Release 副本暂不自动删除，避免丢失尚未镜像的图片。保留 Git 历史。
- 主站源码移除了 638 张重复原图。content/media-history.json 锁定图片仓库版本和文件名。构建时先查同级 global-news-media/media 目录，也可以用 GND_MEDIA_DIR 指定本地原图目录。缺图时读取固定版本的仓库快照，再按需逐张回读。每张均按 SHA-256 验证，无法恢复时中止发布。历史原图只写入构建目录，无需重新部署 Vercel。
- R2 使用单独的公开图片桶。设置变量 GND_R2_ENDPOINT、GND_R2_BUCKET、GND_R2_PUBLIC 和密钥 GND_R2_ACCESS_KEY、GND_R2_SECRET_KEY 后，先手动全量运行 Verify optional R2 image mirror。若任何对象同名但哈希不同，先排查副本，禁止直接切换。通过后将 GND_IMAGE_ORIGIN 改为已验证的公开域名（无尾斜杠）并重新运行 Verify。回退到 https://zwphhxx.github.io/global-news-media 即可。备份桶另行配置，不能公开。
- 新闻归档目录 archive/index.json 只含各日的期次和条数。按北京时间分月存放 archive/YYYY-MM/DD.json，按期和每日页面只取所需日期。正文沿用 articles 下的单篇资料。旧链接、跨期专题和异常降级保留全量归档。
- Vercel 在线首页和文章页读取源站，超时或上游异常时跳转 /standby/ 对应静态页面。可直接打开 /standby/。静态版只在 Vercel 重新构建时更新，页面标明新闻截止时间，行情、外链等外部服务不保证可用。更新时把 standby-revision.txt 改为已通过校验的主线 SHA，再部署 vercel.json、api/entry.js、standby-revision.txt 和 build-standby.sh。不要将备用版当作最新发布回执。
- 每天北京时间 04:11 调度 Reader recovery drill，在临时目录重建全站、逐文件恢复及验证阅读流程。七天内可下载源码版本和校验清单。任务不公开上传恢复 ZIP。需要独立长期对象备份时配置私有 GND_READER_BUCKET 等参数。可在干净检出上运行 python3 backend/prepare_reader.py --thumbnails 后运行 python3 backend/recovery.py pack reader-dist reader.zip 源码SHA，再用 python3 backend/recovery.py recover reader.zip 新目录 ZIP校验值 恢复。使用与工作流相同版本的 Pillow。先查验，后切换，避免覆盖现有服务。

### R2 主图源与 GitHub 故障回退

- 使用专用 R2 公共图片桶。S3 Endpoint 与图片公开域名分别配置。写权限仅限这个桶。两项访问凭据只放在 Actions Secrets，禁止放入前端和 Git 文件。
- 主站的 Verify 成功后，图片镜像工作流读取独立图片仓库最新清单。首次手动选择 full。每个新增对象均先比对存储接口和公开 URL 的 SHA-256，全部通过才发布清单。首次切换前还要核对主站和图片站清单，确保没有滞后的新图。
- 将 GND_IMAGE_ORIGIN 指向通过验证的 GND_R2_PUBLIC 后重新运行 Verify。线上 media-status.json 的 primary、fallbackCount、pending 分别统计 R2、GitHub 图片站、主站临时保留的文件数。前三者之和应等于当期清单文件数。
- 构建时 R2 缺图、探测错误或超时，改用已验证的 GitHub 图片站副本。两处均不可用时，保留主站副本。浏览器加载 R2 图片失败会直接用 GitHub 图片站重试一次。整站回退时将 GND_IMAGE_ORIGIN 恢复为 https://zwphhxx.github.io/global-news-media 后重跑 Verify。保留 Release 暂存和 GitHub 镜像任务。
