# 部署分钟采集器

在本目录执行：

~~~sh
npm ci
npx wrangler@4 deploy
~~~

部署需要有权创建 Worker、Cron 和 Durable Object 的 Cloudflare 账户。部署输出的 workers.dev 域名加上 /headlines.json 即为公开读取端点。核对相邻两次 checkedAt 相差约一分钟。接口仅公开标题、来源、原文链接及时间，采集由 Cron 触发。

在 GitHub 仓库的 Actions variables 中设置 WIRE_ENDPOINT 为该 HTTPS 端点。重新运行 Verify 或推送到 main，GitHub Pages 会采用该地址。Worker 暂不可用时阅读器可读取 GitHub 保存的快照，页面始终标示实际来源检查时间。Worker 后端代码变更后，可在本目录重新部署。
