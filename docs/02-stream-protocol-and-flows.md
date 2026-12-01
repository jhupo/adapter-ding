# Stream 收发流程

每个 Client ID 对应一个 Bot。适配器向钉钉 `/v1.0/gateway/connections/open` 申请票据，订阅机器人消息、卡片回调和开放平台事件，随后用票据建立 WebSocket。连接成功调用 `bot_connect()`，连接退出调用 `bot_disconnect()`。平台主动要求断开时立即重新申请票据，异常断线则退避重试。

开放平台事件使用 `EVENT` 帧，握手 topic 为 `*`。事件名取自帧头 `eventType`，相同 `eventId` 在机器人的去重窗口内只派发一次。提交到 NoneBot 任务组后回复 `SUCCESS`，报文无法解析时回复 `LATER`。确认表示适配器已接收，插件需要持久化或重试的业务由插件处理。[钉钉事件推送服务](https://open.dingtalk.com/document/development/develop-stream-mode-push-server)

收到系统 ping 时在原连接回复 ACK。适配器根据回调 topic 构造消息或卡片事件，提交到 NoneBot 任务组后确认收包。解析失败的已识别回调返回失败 ACK。同一机器人的重复投递在去重窗口内只派发一次。不同 Bot 独立去重，收包循环继续读取下一帧。

卡片点击优先按卡片 ID 和 `content.eventId` 去重。缺少点击事件 ID 时回退到 Stream 帧的 `messageId`。插件可读取 `event.event_id`，在需要跨进程或重启去重时保存它。

消息回复由 Bot 检查事件归属和回复地址的有效期，通过 NoneBot API 钩子将文本交给适配器，再由 HTTP 驱动投递至当前会话。平台错误回执会传播给调用方。

卡片回复同样经过 NoneBot API 钩子。适配器按机器人缓存应用令牌，调用 AI 卡片创建投递接口，将每条 A2UI 消息分别编码成 JSON 字符串。群聊使用会话 ID，机器人私聊使用回调中的 staffId。按钮和表单经 Stream 回到插件，插件可用 `out_track_id` 关联发送回执与点击。
