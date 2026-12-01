# 变更日志（Changelog）

本文件遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 规范，版本号遵循 [语义化版本（Semantic Versioning）](https://semver.org/lang/zh-CN/)。

## [Unreleased]

- 宿主通过 NoneBot2 Driver 注册适配器，每个机器人的 Client ID 对应一个 `Bot.self_id`。
- 机器人消息和卡片回调携带会话上下文，附件以消息段传递引用。
- 开放平台订阅事件通过 `SubscriptionEvent` 派发给 matcher。
- 支持在当前会话回复文本和 A2UI 卡片，附通知、确认按钮及表单示例。
