# 事件订阅

`EVENT` 帧按 `headers.eventType` 路由到 `nonebot.adapters.dingtalk.events` 中的类型化事件类；未注册或帧头缺 `eventType` 时回退为泛型 `SubscriptionEvent`。

## 公共字段

`SubscriptionEvent`（`event.py`）：

| 字段 | 来源 |
| --- | --- |
| `self_id` | 当前机器人 Client ID |
| `event_type` | `headers.eventType` |
| `event_id` | `headers.eventId` |
| `corp_id` | `headers.eventCorpId` |
| `born_time` | `headers.eventBornTime` |
| `data` | 帧 `data` 原始字典 |

`get_type()` 返回 `"notice"`，`get_event_name()` 返回 `notice.{event_type}`。数据里的键会按别名填充到具体类的字段上，基类字段（`event_type`/`event_id`/`corp_id`/`born_time`/`data`）以帧头为准。

## 已注册事件

| eventType | 事件类 | 主要字段 |
| --- | --- | --- |
| `chat_add_member` | `ChatAddMemberEvent` | `time_stamp`、`chat_id`、`open_conversation_id`、`user_ids`、`union_ids`、`operator`、`operator_union_id` |
| `chat_remove_member` | `ChatRemoveMemberEvent` | 同上 |
| `chat_update_owner` | `ChatUpdateOwnerEvent` | `owner`、`time_stamp`、`operator_union_id`、`open_conversation_id` |
| `chat_update_title` | `ChatUpdateTitleEvent` | `title`、`chat_id`、`operator`、`operator_union_id`、`open_conversation_id` |
| `chat_quit` | `ChatQuitEvent` | `time_stamp`、`chat_id`、`operator`、`operator_union_id`、`open_conversation_id` |
| `chat_disband` | `ChatDisbandEvent` | 同上 |
| `robot_msg_recall` | `RobotMessageRecallEvent` | `union_id`、`operate_time`、`robot_code`、`open_conversation_id`、`user_id`、`process_query_key` |
| `robot_msg_read` | `RobotMessageReadEvent` | 同上 |
| `chat_template_change` | `ChatTemplateChangeEvent` | `template_id`、`status`、`changed_time_stamp`、`open_conversation_id`、`operator` |
| `im_cool_app_install` | `CoolAppInstallEvent` | `cool_app_code`、`robot_code`、`open_conversation_id`、`open_conversation_corp_id`、`operate_time`、`operator` |
| `im_cool_app_uninstall` | `CoolAppUninstallEvent` | 同上 |
| `single_conversation_cool_app_install` | `SingleChatCoolAppInstallEvent` | 同上 + `single_chat_other_user_id` |
| `single_conversation_cool_app_uninstall` | `SingleChatCoolAppUninstallEvent` | 同上 |
| `user_modify_org` | `UserModifyOrgEvent` | `time_stamp`、`user_ids`、`diff_info` |
| `user_add_org` | `UserAddOrgEvent` | `time_stamp`、`user_ids` |
| `user_leave_org` | `UserLeaveOrgEvent` | `union_id`、`ding_id`、`user_id` |
| `bpms_instance_change` | `BpmsInstanceChangeEvent` | `process_instance_id`、`process_code`、`change_type`、`title`、`create_time`、`finish_time`、`business_id`、`staff_id`、`url`、`version`、`biz_category_id`、`business_type` |
| `bpms_task_change` | `BpmsTaskChangeEvent` | 同上 + `task_id`、`remark` |
| `workflow_instance_change_broadcast` | `WorkflowInstanceChangeBroadcastEvent` | `result`、`process_instance_id`、`process_code`、`change_type`、`title`、`create_time`、`finish_time`、`business_id`、`staff_id`、`url`、`version` |
| `workflow_task_change_broadcast` | `WorkflowTaskChangeBroadcastEvent` | 同上 + `task_id`、`remark` |

注册表为 `events.SUBSCRIPTION_EVENTS`（`eventType -> 事件类`）。

## 订阅范围

`Adapter` 握手时按 `dingtalk_event_subscriptions`（默认 `["*"]`，支持 Glob）订阅 `EVENT`。匹配 `headers.topic` 或 `headers.eventType`；未匹配的帧回 ACK `code=404` 且不派发。

## 幂等

`EVENT` 帧的幂等键为 `EVENT:{headers.eventId}`（缺失时回退 `{topic}:{messageId}`）。ACK 成功后写入去重窗口，重复投递只派发一次。需要跨进程或重启去重时，插件应自行持久化 `event.event_id`。
