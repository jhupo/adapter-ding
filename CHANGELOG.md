# 变更日志（Changelog）

本文件遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 规范，版本号遵循 [语义化版本（Semantic Versioning）](https://semver.org/lang/zh-CN/)。

## [Unreleased]

- 宿主通过 NoneBot2 Driver 注册适配器，每个机器人的 Client ID 对应一个 `Bot.self_id`。
- 机器人消息和卡片回调携带会话上下文，附件以消息段传递引用。
- 开放平台订阅事件通过 `SubscriptionEvent` 派发给 matcher。
- 支持在当前会话回复文本和 A2UI 卡片，附通知、确认按钮及表单示例。
- 支持向指定群或用户主动发送模板消息，并返回逐用户的失败信息（如有）。
- 解析失败的回调返回失败 ACK，卡片点击优先按点击事件 ID 去重。
- 支持更新已投递的 A2UI 卡片，校验投递回执，OpenAPI 报错时显示平台错误码和返回的所需权限。
