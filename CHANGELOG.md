# 变更日志（Changelog）

本文件遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 规范，版本号遵循 [语义化版本（Semantic Versioning）](https://semver.org/lang/zh-CN/)。

## [Unreleased]

## [0.5.2] - 2026-12-17

### 破坏性变更

- 直接构造消息段，移除 `MessageSegment.*()` 工厂；使用 NoneBot 的模板注册机制保留 `:at`、`:text`、`:file`、`:image` 和 `:feed_card`。
- 主动发送统一为 `send_group_message(group_id, message)` 和 `send_private_message(user_ids, message)`，移除六个按类型发送的方法。原始 `msg_key`、`msg_param` 改用 `call_api("send_message", ...)`。见[迁移说明](README.md#从-051-升级到-052)。

### 调整

- 统一链接、媒体和群聊/私聊的发送处理；先校验目标，再按需上传。附件下载的大小预检与参数校验集中在端点层。

## [0.5.1] - 2026-12-17

### 破坏性变更

- 默认仅接收机器人消息和模板卡片回调。订阅事件移至[可选内置插件](docs/05-events.md)，仅保留已读、撤回两种专用类型，配置改为精确事件名列表。
- 移除群内机器人查询与机器人快捷入口管理方法及对应 `call_api` 端点。
- 修正[模板卡片](docs/04-template-cards.md)请求结构，更新接口使用 `private_data`，移除 `user_private_data` 和 `out_update_id`。私有变量按用户 ID 分组。

### 新增

- `DINGTALK_LANGUAGE` 可选择中文或英文 Stream 日志与内置插件说明。

## [0.5.0] - 2026-12-17

### 破坏性变更

- 统一机器人配置、模板卡片、权限、异常、已读查询与文件下载的命名。`GROUP_MEMBER` 改名为 `INTERNAL`，仍表示同组织身份。旧名称不再保留。公开接口、API 钩子及已保存按钮数据的迁移见 [README](README.md#从-04x-升级到-050)。
- 拒绝会丢失消息段的混合回复、字符串形式的 ID 集合、非法下载参数及损坏的卡片回调。旧网关 `errcode` 必须为整数。

### 修复

- 修复 ActionCard 经 NoneBot 字典还原后按钮内容损坏的问题，统一主动发送与会话回复的参数校验和请求体。
- 无响应块时不再覆盖已存在的文件；下载取消时清理临时文件。限制上传文件的读取量，统一改名后的文件类型推导。
- 区分 Stream 解码错误与程序异常，复用框架消息构造、响应头和异常日志，合并重复的参数及网关错误处理。

## [0.4.1] - 2026-12-08

### 变更

- 内部重构，公开 API 与行为不变：会话回复的消息段拼装、出站媒体与模板卡片投递移到 `internal/reply.py`，`Bot` 只保留 typed 方法与 `send()` 分派；下载上限的默认值收敛到 `internal/endpoints/media.py` 的 `resolve_max_bytes()`；主动发送目标校验不再重复抛错。

## [0.4.0] - 2026-12-08

### 破坏性变更

- 卡片只支持新版卡片平台的模板卡片：删除 AI/A2UI 卡片接口与模型，删除 `bot.send_card()`、`bot.update_card()`、`call_api("send_card")`、`call_api("update_card")` 与旧 `Card(messages, summary=..., annotations=..., flow_status=...)` 签名。新签名：`MessageSegment.card(card_template_id, out_track_id, *, card_data, private_data)`，更新用 `bot.update_template_card()`。
- 事件订阅与卡片回调只走 Stream：删除 `bot.register_card_callbacks()`、`call_api("register_card_callbacks")` 与 `POST /v1.0/card/callbacks/register`，`create_template_card()` 与 `Card` 段不再接受 `callback_type` / `callback_route_key`，创建请求固定 `callbackType: "STREAM"`。
- `CardCallbackEvent` 字段重写：`action_name`、`context` 移除，改为 `action_ids`、`params`、`content`；事件类型为 `notice`。
- 内部实现下沉到 `internal/`：`models/payload.py` 删除，协议与连接迁到 `internal/protocol.py`、`internal/stream.py`，接口处理器迁到 `internal/endpoints/`。`Adapter` 不再暴露 `request_json()` 与 `_api_*` 方法。
- `bot.send()` 去掉 `at_all` 参数，保留 `at_sender`。

### 新增

- 新版模板卡片：创建并投放（`POST /v1.0/card/instances/createAndDeliver`）与实例更新（`PUT /v1.0/card/instances`），投放失败项抛 `CardDeliveryError`。
- 20 个类型化订阅事件（`events.py`），按 `headers.eventType` 路由，未注册事件回退 `SubscriptionEvent`。
- 消息段新增 `Link`、`ActionCard`、`FeedCard`、`Empty`；回复面支持 link、actionCard、feedCard、empty，出站图片/文件自动改走主动发送。
- 新增异常 `ApiRejected`（新网关业务错误码）。
- 新增配置项 `dingtalk_event_subscriptions`（默认 `["*"]`，支持 Glob）与 `dingtalk_request_timeout`。
- 新增权限 `GROUP_MEMBER`、`EXTERNAL`。

### 修复

- Stream 协议：校验 `specVersion`；CALLBACK ACK 的 data 由 `{"response": null}` 改为 `{}`；未知 topic 回 404（原先 500）；先 ACK 再去重与分发；去重键按帧类型区分；握手带 `localIp` 与事件订阅。
- 媒体上传在 token 失效（40001/40014）时用 `gettoken` 回退重试一次；下载落盘按文件名或 `Content-Disposition` 修正 `.file` 扩展名，失败清理临时文件。

## [0.2.1] - 2026-12-02

- 损坏的 Stream JSON 报文不会导致重连。可识别的回调中，带有效消息 ID 的损坏报文会收到失败 ACK。
- 忽略无效的 Stream 帧消息 ID，避免缺少有效 ID 的独立卡片点击被误去重。

## [0.2.0] - 2026-12-01

- 新增已投递 A2UI 卡片的更新接口，支持分段更新文字。
- 支持向指定群或用户主动发送模板消息，并返回逐用户的失败信息（如有）。
- 解析 A2UI 按钮的动作名和上下文，优先按点击事件 ID 去重。
- 解析失败的 Stream 回调返回失败 ACK，损坏的外层帧不会中断收包。
- 校验卡片投递回执，并在 OpenAPI 报错时显示平台错误码和返回的所需权限。
- 保留结构异常的富文本原数据供插件处理。

## [0.1.0] - 2026-12-01

- 宿主通过 NoneBot2 Driver 注册适配器，每个机器人的 Client ID 对应一个 `Bot.self_id`。
- 机器人消息和卡片回调携带会话上下文，附件以消息段传递引用。
- 开放平台订阅事件通过 `SubscriptionEvent` 派发给 matcher。
- 支持在当前会话回复文本和 A2UI 卡片，附通知、确认按钮及表单示例。
