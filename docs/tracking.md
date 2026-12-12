# 专题与事件 · tracking-v1

新闻沿用 topic 对象的 id、label。声音和公司在已有来源支持专题归属时，从 topicCatalog 选 topicId，记录 topicSourceUrl。已核同事件只有唯一专题时可继承，冲突留待复核。热榜自身不能作为关联依据。未经核实不按公司名、标题相似度归并。

- tracking.json 使用 TRACKING_V1。topics 按收录窗口倒序，单条含 id、label、channel、count、articles、updated、headline、version 和 path。count 统计进展，articles 保留各方报道数。version 是进展身份集合摘要，单纯改题、补图或增加同一进展的视角不会产生未读。首页沿用 HOME_INDEX_V1，tracking 为已选专题摘要。
- path 指向 TRACKING_TOPIC_V1 单专题文件。nodes 中的 items 是各视角的文章链接信息。事件内有明确 updateId 才另计进展，不同事件绝不因 updateId 一致而合并。没有事件身份时各稿独立保留。仅作背景的声音另列，不能作为新增事实。可选 status、watch、background、comparison 和 terms 只取自对应稿件。
- 例如 tsmc-monthly-revenue 的 11 月公告和新闻归在同一节点，其他月份仍保留独立节点。?topic=tsmc-monthly-revenue、?view=events 和 ?view=events&event=tsmc-november-revenue-2026-12-10 兼容。gnd.follows.v1 仅在当前浏览器保存专题 ID 与已阅版本，独立于文章收藏。
