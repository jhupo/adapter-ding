# 机器人接口

所有接口处理器位于 `nonebot/adapters/dingtalk/internal/endpoints/`，由 `Adapter._call_api` 按 `ENDPOINT_HANDLERS` 查表调用。新网关（`api.dingtalk.com`）用 `x-acs-dingtalk-access-token` 请求头，旧网关（`oapi.dingtalk.com`）用 query 参数。

## 会话回复与主动发送

| Bot 方法 | 处理器 | 路径 | 约束 |
| --- | --- | --- | --- |
| `send(event, message, *, at_sender=False)` | `message.send_reply` | `sessionWebhook` | 仅 https + `oapi.dingtalk.com` + 443；地址缺失或过期直接抛错 |
| `send_group_message(group_id, msg_key, msg_param, *, cool_app_code=None)` | `message.send_proactive_message` | `POST /v1.0/robot/groupMessages/send` | `msgParam` ≤ 15000 字节 |
| `send_private_message(user_ids, msg_key, msg_param)` | `message.send_proactive_message` | `POST /v1.0/robot/oToMessages/batchSend` | 1–20 个 staffId |
| `send_link(...)` | `message.send_proactive_message` | `sampleLink` | `group_id` 与 `user_ids` 二选一 |
| `send_action_card(...)` | `message.send_proactive_message` | `sampleActionCard` / `sampleActionCard2` | 整体跳转与独立跳转二选一 |
| `send_audio(source, *, duration, ...)` | `message.send_proactive_message` | `sampleAudio` | 自动上传语音 |
| `send_video(source, *, duration, cover=None, ...)` | `message.send_proactive_message` | `sampleVideo` | 可选封面图 |
| `send_file(source, ...)` / `send_image(source, ...)` | `message.send_proactive_message` | `sampleFile` / `sampleImageMsg` | bytes / Path / 已有 mediaId |

主动发送回执必须含 `processQueryKey`；单聊允许只有 `invalidStaffIdList` / `flowControlledStaffIdList`（全部被拒），否则抛 `DingTalkProtocolError`。

新网关在 HTTP 非 2xx 时映射业务错误码 `send.too.fast`、`too.many.group`、`too.many.people`、`param.idempotencyConflict` 为 `ApiRejected`，其余为 `NetworkFailure`。旧网关按 `errcode` 校验，非 0 抛 `LegacyApiRejected`。

## 已读查询与撤回

| Bot 方法 | 路径 | 约束 |
| --- | --- | --- |
| `query_group_message_read_status(open_conversation_id, process_query_key, *, max_results=100, next_token=None)` | `POST /v1.0/robot/groupMessages/query` | `max_results` 1–100 |
| `query_private_message_read_status(process_query_key)` | `GET /v1.0/robot/oToMessages/readStatus` | query 值按 URLEncoding 编码；24 小时内有效 |
| `recall_group_messages(open_conversation_id, process_query_keys)` | `POST /v1.0/robot/groupMessages/recall` | 1–20 条 |
| `recall_private_messages(process_query_keys)` | `POST /v1.0/robot/otoMessages/batchRecall` | 1–20 条，24 小时内有效 |

## DING

| Bot 方法 | 路径 | 约束 |
| --- | --- | --- |
| `send_ding(content, receiver_user_ids, *, remind_type=1, call_voice=None)` | `POST /v1.0/robot/ding/send` | 应用内 ≤ 200 人，短信/电话 ≤ 20 人；回执必须含 `openDingId` |
| `recall_ding(open_ding_id)` | `POST /v1.0/robot/ding/recall` | 须使用发送时的同一 `robotCode` |

## 机器人管理

| Bot 方法 | 路径 |
| --- | --- |
| `query_group_robots(open_conversation_id)` | `POST /v1.0/robot/groups/robots/query` |
| `set_robot_plugins(plugin_info_list)` | `POST /v1.0/robot/plugins/set` |
| `query_robot_plugins()` | `POST /v1.0/robot/plugins/query` |
| `clear_robot_plugins()` | `POST /v1.0/robot/plugins/clear` |

## 媒体

| Bot 方法 | 处理器 | 说明 |
| --- | --- | --- |
| `upload_media(data, filename=None, *, media_type="file", content_type=None)` | `media.upload` | 旧网关 `oapi.dingtalk.com/media/upload`；上限：文件/图片/视频 20MB、语音 2MB；`errcode` 40001/40014 时用 `gettoken` 回退重试一次 |
| `get_file_download_url(target)` | `media.get_file_url` | `POST /v1.0/robot/messageFiles/download`，校验 `downloadUrl` 的 scheme 与 host |
| `download_file(target, *, max_bytes=None, chunk_size=...)` | `media.download_bytes` | 流式下载到内存，同时检查 `Content-Length` 与累计字节 |
| `download_file_to_path(target, dest, *, max_bytes=0, chunk_size=..., filename=None)` | `media.download_to_path` | O(1) 内存落盘；`.file` 落地名按 `filename` 或 `Content-Disposition` 修正扩展名；失败清理临时文件 |

`target` 可以是 `download_code` 字符串，也可以是带 `download_code` 的附件段（会先用段的 `size` 做前置校验）。

`max_bytes=0` 表示不限，负数无效；`chunk_size` 必须为正整数。内存下载未指定上限时使用配置值，落盘默认不限。驱动未返回任何响应块时无法确认 HTTP 状态，抛出 `NetworkFailure` 并保留原目标文件；明确返回 HTTP 200 空块则允许空文件。取消时清理临时文件。

发送本地文件时最多读取上传上限加一字节。文件类型优先使用显式 `file_type`，其次使用最终文件名后缀，否则为 `bin`。`user_ids`、`receiver_user_ids` 和 `process_query_keys` 必须是非字符串序列。

## 鉴权

`Bot.get_access_token()` 缓存新网关 `/v1.0/oauth2/accessToken`，按 `expireIn - 60s` 提前刷新，并用 `anyio.Lock` 保证并发只取一次。旧网关回退使用 `oapi.dingtalk.com/gettoken`。
