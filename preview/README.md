# GND 2.0 阅读样刊

独立设计预览，基准 0fdaf59。用现有生成器读取冻结稿和修订，再生成单文件。无需启动服务器，未加入 Pages 产物或生产采编路径。

```sh
python3 backend/prepare_reader.py
python3 preview/build.py /tmp/GND-2.0.html
node --check preview/reader.js
# 可选，需本机 Playwright、Chrome 和 WebKit
node preview/smoke.cjs /tmp/GND-2.0.html
```

如需指定 Playwright 安装路径，设置环境变量 PLAYWRIGHT_MODULE。构建脚本仅使用 Python 标准库。样刊内嵌图片与文字，行情、原始出处、正式站需联网。

## 验收

1. 首页查看头条、动态及编辑精选。从头条进入事件追踪，核对两个月的营收和两个栏目入口。事件关系只取共用 eventId，时间线展示收录窗口。
2. 搜索 2330，打开台积电公司稿，点正文下划线词语查看公司资料及释义。收藏、返回、刷新，检查关键词和收藏。
3. 全球新闻默认收起筛选。按日期筛选后进入末篇，再返回核对位置。声音和公司直接展示列表。
4. 切换深色及字号，查看无图文章，核对窄屏没有孤立图片标签。真机 Safari 另测。

## 边界

edition.json 固定选取 25 篇历史稿，指定本期版面及少数展示标题、导语和来源稿中已有的两个月数据。此处仅验证阅读设计，不能代替实时编排或事实复核。搜索和收藏仅限样刊，存储键 gnd-preview-v2。浏览器禁止本地存储时仅本次有效。正式站旧分享、收藏和任务均保持原样。回退时移除 preview 目录即可。
