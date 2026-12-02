# 变更日志（Changelog）

本文件遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 规范，版本号遵循 [语义化版本（Semantic Versioning）](https://semver.org/lang/zh-CN/)。

## [Unreleased]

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
