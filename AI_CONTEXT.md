# ZCZ Motors CRM 技术接手指南

先读[业务需求](./docs/REQUIREMENTS.md)和[验收优先级](./docs/ACCEPTANCE.md)，再按下面的顺序打开源码。仓库只交付开发版本。以下接口和函数来自本快照；业务验收目标与已验证范围分别列出。

## 一、边界与现状

Derek 负责卡车，Henry 负责新车，Frank 负责二手车和车源状态。三名销售有权决定本人提交的文字及报价。AI 首问明确身份，客户再次来信即停止自动接话。有效客户进入个人待办。已读或首答前连发多条都不能代替第二轮来信。原始历史与工作台资格分开保留。

| 模块 | 代码可查的部分 | 尚待验证或实现 |
| --- | --- | --- |
| 收件、对话和接手 | 有签名校验、持久化、号码绑定、历史对话及资格判断，模拟覆盖已绑定客户 | 新身份补绑、真实历史完整度、手机端收到更新所需时间 |
| 中文代回 | 有提交、翻译选择、时效与内容校验、发送状态及回执逻辑 | 实际模型权限和任意句翻译、三人真实外发、停联与纯人工回复的区分、跨设备防重 |
| 媒体和语音 | 有选取、录音、转写、上传、历史下载和文件检查代码 | 正式发送服务拦下附件。旧媒体可能缺原件。语音可能混淆“看车”和“开车”。自动遮牌和完整隐私复核未验收 |
| 销售演示 | 独立模拟库、库存、审批、销售分工、词表和复盘试验 | 不能把演示库行为、旧审批文案、试发结果当作生产流程。需逐项对照正式代码 |
| 发布 | 有模拟器构建、Mac 编译和离线测试入口 | 无真实密钥、线上环境或真机签名。没有证据保证三部手机已装同一正式版本 |

## 二、从销售点击「代我回复」追到发送结果

1. [Actions.swift](./客户管理/iPhone/ZCZCRM/Actions.swift) 的 `AssistantForm` 调用 [Store.swift](./客户管理/iPhone/ZCZCRM/Store.swift) 的 `submit`，提交类型为 `assistant`。模式 `reply` 对应本人主动提交。语音入口为 `beginVoice` 和 `submitVoice`，识别见 [VoiceReply.swift](./客户管理/iPhone/ZCZCRM/VoiceReply.swift)。图片入口另看 [ReplyPicker.swift](./客户管理/iPhone/ZCZCRM/ReplyPicker.swift)。应用入口为 [ZCZCRMApp](./客户管理/iPhone/ZCZCRM/ZCZCRMApp.swift)。
2. [工作台请求处理](./客户管理/手机私有版/worker/handler.mjs) 的 `fetch` 分派 `/mobile` 等请求。[mobile.mjs](./客户管理/手机私有版/worker/mobile.mjs) 的 `mobileApi`、`updateQueue`、`takeQueue` 和 `acceptResults` 管理用户范围、任务和结果。依赖受保护的身份入口和私有对象存储。不能让公网请求自行指定用户身份。
3. [实时桥](./客户管理/实时桥.mjs) 的 `start`、`observe` 与[手机同步](./客户管理/手机同步.mjs) 的 `synchronize` 协作。主机经 `/internal/pull` 取任务，`processPending` 交给 [mobile_actions.py](./客户管理/mobile_actions.py) 的 `process → _one → _once → _apply`。手机操作回执按标识去重，回复交给 [assistant_queue.py](./客户管理/assistant_queue.py) 的 `submit`，保留版本和唯一标识。单机页面也可从 [Handler.do_POST](./客户管理/crm.py) 的 `/assistant` 到达同一队列。入队只说明已接收任务。
4. [sales_service.py](./客户管理/sales_service.py) 的 `Service.run`、`Service.handle` 检查时效、附件、当前对话及发送模式。[sales_language.py](./客户管理/sales_language.py) 的 `detect`、`translate` 有固定用语和受限翻译路径。查看 `_fixed` 和 `_bounded_model`。不能据文件名推断已接通 Luna。队列的 `_translation_issue` 会检查容易出错的数字和语气。
5. 若任务含 `mediaIds`，当前 `handle` 会转为 `needs_info`。若超过一分钟、直发未启用或渠道窗口不满足，也可能保留为待处理。相关分支在[发送状态](./客户管理/sales_gate.py)的 `read` 和 `Service.enabled`、`fresh`、`window`。正式发送逻辑与[测试号专用模块](./客户管理/ycloud_outbound.py)分开。禁止把测试号码校验直接删除后作为生产实现。
6. 条件满足才会调用 [sales_wire.send](./客户管理/sales_wire.py)，发送前再次检查对象和版本。已尝试但结果不明会标为 `uncertain`。查 [sales_reconcile.py](./客户管理/sales_reconcile.py) 的 `remember`、`restore` 和 [sales_receipt.py](./客户管理/sales_receipt.py) 的 `status`、`archive_sent`。确认结果后 `Service.received` 调用 `finish`，通过 `/internal/publish` 更新工作台。手机侧 `watchUpdates` 和 `refresh` 读取。必须区分受理、实发、送达、已读和失败。

回归入口为 [test_mobile_sync.mjs](./客户管理/test_mobile_sync.mjs)、[test_mobile_actions.py](./客户管理/test_mobile_actions.py)、[test_assistant_queue.py](./客户管理/test_assistant_queue.py)、[test_sales_service.py](./客户管理/test_sales_service.py)、[test_sales_reconcile.py](./客户管理/test_sales_reconcile.py)、[test_sales_receipt.py](./客户管理/test_sales_receipt.py)。这些模拟分别覆盖局部调用，尚未替代真实多设备全程验收。

## 三、客户来信与媒体

- [通知网关](./客户管理/专用接收/worker/index.js) 的 `main` 处理短时路由、探测和通知转发。[本机 Bridge.accept](./客户管理/ycloud_live.py) 解封并把通知交给 [ycloud_crm.receive](./客户管理/ycloud_crm.py) 检查签名、账号与事件。通过 [whatsapp_events._commit](./客户管理/whatsapp_events.py) 持久化。识别业务号、对端和消息 ID，重复通知不能重复入账。单独的 `销售助手` 目录还有同名模块，两者不能混用。
- 事件的 `grouped`、`journal` 和 `candidates` 供归档或候选匹配。用 [crm.py](./客户管理/crm.py) 的 `bind_phone`、`snapshot`、`full_snapshot`，结合 [archive.enrich](./客户管理/archive.py) 和 [history_sources.collect](./客户管理/history_sources.py) 追踪数据。查 [handoff.qualified_at 与 workspace](./客户管理/handoff.py) 如何决定工作台可见性。首询依据见 [first_ad.fields](./客户管理/first_ad.py)，需求拆分见 [demands.py](./客户管理/demands.py)。同尾号不能代替完整身份。
- [inbound_assets.py](./客户管理/inbound_assets.py) 的 `enqueue`、`process_one` 配合 [ycloud_media.download](./客户管理/ycloud_media.py)。[history_media.py](./客户管理/history_media.py) 的 `annotate`、`ingest`、`http_part` 管理媒体索引及分块读取。再看 [uploadHistory](./客户管理/手机同步.mjs)、[storeHistory](./客户管理/手机私有版/worker/history.mjs)、[HistoryMedia.swift](./客户管理/iPhone/ZCZCRM/HistoryMedia.swift)。只有文字占位时，先追原始事件是否含媒体标识、下载是否成功，再查关联、权限、校验和展示。无原件不得伪造。
- 核心集成样例见 [test_api_phone.mjs](./客户管理/test_api_phone.mjs)、[test_ycloud_live.py](./客户管理/test_ycloud_live.py)、[test_handoff.py](./客户管理/test_handoff.py)、[test_history_media.py](./客户管理/test_history_media.py) 和 [test_media_sync.mjs](./客户管理/test_media_sync.mjs)。重点复测长时间离线、新消息插入、上传中退出及号码改绑。

## 四、数据、接口与运行顺序

| 范围 | 数据与权限 |
| --- | --- |
| 本机 CRM | [crm.py](./客户管理/crm.py) 在 SQLite 维护 actions 和 wa_numbers。客户编号与完整电话分开。按客户拆分的档案由 [archive.py](./客户管理/archive.py) 管理 identity、profiles 和 messages。 |
| 收件与交办 | 事件库用 account 限定账号，messages 以 mid 去重，receipts 记录对端、状态和时间。本机交办使用 aq_jobs、aq_nonces、aq_events、aq_checks、aq_previews、aq_first_ads。手机操作回执另存。两套 messages 表分属不同数据库。 |
| 线上工作台 | [网站说明](./docs/WEB.md)列出私有存储 BUCKET 及网关 DB 的配对要求。[网关迁移](./客户管理/专用接收/drizzle/0000_route.sql)创建 bridge 单行目标表。平台的用户及主机鉴权需另配。 |
| 演示库 | [Desk](./客户管理/销售助手/desk.py) 和 [schema.sql](./客户管理/销售助手/schema.sql) 维护模拟会话、车源、工作项和发件箱。随附的 CSV 是演示数据和模板。 |

本机最小请求为 `GET /check`，响应为 `{"app":"zcz-motors-crm-1","version":"2.0"}`。同源请求 `GET /list` 的空库响应包含 `{"rows":[],"directRows":[]}`，这里只展示两个字段。媒体接口为 `GET /history-media` 和 `POST /media`，遵守来源校验和内容类型检查。可运行的请求和造数见 [smoke.py](./scripts/smoke.py)，签名样本见 [test_api_phone.mjs](./客户管理/test_api_phone.mjs)。示例不提供可用认证。

按 [README](./README.md) 先跑本机和独立演示，再分别构建两个 Worker 和苹果端。在独立联调环境先配授权和持久化，再开通知转发及签名验证，最后才允许测试号出站。没有现成的云端部署清单、生产数据库迁移包或已授权模型。以下模块不可直接部署到业务号。

- [首接规则](./客户管理/首接.py)的 `eligible`、`reserve` 与[首接话术](./客户管理/首接话术.py)的 `compose` 用于首问。查看[回访](./客户管理/回访.py)的 `human`、`due`、`reserve`。记录候选或预留任务不等同于已发送。历史[复联](./WhatsApp翻译/三国值班/复联.py)保留旧日期兼容逻辑，不应用旧批次日期限制新客户。
- 接入配置入口见 [配置样例](./.env.example)、[密钥存储代码](./客户管理/ycloud_vault.py)、[苹果端交接](./docs/APPLE.md)及[脱敏安装流程参考](./docs/apple-reference)。历史真机操作代码仅以不可执行参考文本保留。独立站点和号码均须从授权的测试环境取得，按实际接口配置，不能把占位值当作可用凭据。
- 先对照[验收清单](./docs/ACCEPTANCE.md)逐项记录结果。原业务数据、聊天和真实运营例外均在交付范围外，需要在业务方控制下单独做兼容和恢复验证。
