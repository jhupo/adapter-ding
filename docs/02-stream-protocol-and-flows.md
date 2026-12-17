# Stream 收发流程

每个 Client ID 对一个 Bot。`internal/stream.py` 的 `StreamClient` 向钉钉 `/v1.0/gateway/connections/open` 申请一次性票据（有效期 90s），握手体带 `clientId`/`clientSecret`/`subscriptions`/`ua`/`localIp`，随后用票据建立 WebSocket。连接成功回调 `bot_connect()`，连接退出回调 `bot_disconnect()`。平台下发 `SYSTEM/disconnect` 时不 ACK 并立即重新握手；异常断线按 1s→30s 退避加抖动重试。[钉钉 Stream 模式推送服务](https://open.dingtalk.com/document/development/develop-stream-mode-push-server)

## 帧与 ACK 时序

`internal/protocol.py` 负责纯协议处理：校验 `specVersion == "1.0"`、建模 `headers`、解码 `data`（对象或 JSON 字符串）、生成 ACK 与幂等键。

- `SYSTEM/ping`：原样回传 `data`，`messageId` 不变。
- `SYSTEM/disconnect`：不 ACK，直接重新握手。
- `CALLBACK`（机器人消息、卡片回调）：ACK 的 `data` 为 `{}`。
- `EVENT`：ACK 的 `data` 为 `{"status": "SUCCESS"}`。
- 未订阅的 topic：ACK `code=404`。

Stream 帧超时 3s、卡片回调超时 2s，所以**先 ACK、再去重、最后分发**：ACK 成功后把幂等键写入 `DeduplicationCache`，已存在则丢弃；随后 `Adapter._dispatch_frame` 解析事件并提交到 NoneBot 任务组。报文非法（JSON 损坏、`specVersion` 不支持、headers 非对象）直接丢弃且不 ACK；数据解析失败仍已 ACK，只记录日志。

## 去重键

| 帧 | 幂等键 |
| --- | --- |
| `EVENT` | `EVENT:{headers.eventId}`，缺失时回退 `{topic}:{messageId}` |
| 机器人消息 | `{topic}:{data.msgId}`，缺失时回退 `messageId` |
| 卡片回调 | `{topic}:{headers.messageId}:{outTrackId}` |

不同 Bot 各自维护一个去重窗口，互不影响。

## 订阅

默认只订阅两个 `CALLBACK`：`/v1.0/im/bot/messages/get` 和 `/v1.0/card/instances/callback`。
加载[内置事件插件](05-events.md)后，握手追加 `EVENT:*`，与[钉钉 Python Stream SDK](https://github.com/open-dingtalk/dingtalk-stream-sdk-python/blob/main/dingtalk_stream/stream.py)一致。已订阅的 `EVENT` 先成功 ACK，再去重，最后由插件按 `headers.eventType` 精确筛选。不在名单内的事件不分发，不返回 404。

## 事件与回复

消息回复由 `Bot.send` 检查事件归属（`event.self_id`）、会话地址与有效期，再由 `internal/reply.py` 把消息段拼成回复体，通过 NoneBot API 钩子交给 `internal/endpoints/message.py` 投递到 `sessionWebhook`。回复里的出站媒体段与模板卡片段同样由 `internal/reply.py` 处理：媒体复用群聊和私聊主动发送入口，在 `send_message` 端点校验目标后按需上传，卡片按群会话 ID 或私聊 staffId 拼出 `openSpaceId` 走 `internal/endpoints/card.py` 创建投放。按钮与表单经 Stream 回到插件，卡片回调只回空 ACK，更新用 `bot.update_template_card()`。
