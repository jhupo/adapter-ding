# 可选插件：机器人消息通知

默认不订阅开放平台 `EVENT`。机器人单聊、群聊、卡片点击和表单提交都属于 `CALLBACK`，不需要加载插件。查询已读状态和主动撤回也不依赖插件。

## 启用

在钉钉开发者后台选择 [Stream 模式推送](https://open.dingtalk.com/document/development/configure-stream-push)，勾选需要的事件并开通权限。注册 `Adapter` 后、启动前加载插件，再验证连接通道。可以在业务插件中直接用 NoneBot 的 `require` 加载并声明依赖：

```python
from nonebot import on_type, require
from nonebot.log import logger

require("nonebot.adapters.dingtalk.builtins.dingtalk_events")
from nonebot.adapters.dingtalk.builtins.dingtalk_events import RobotMessageReadEvent


@on_type(RobotMessageReadEvent).handle()
async def on_read(event: RobotMessageReadEvent) -> None:
    logger.info("Read receipt: {}", event.process_query_key)
```

也可以在入口调用 `nonebot.load_plugin("nonebot.adapters.dingtalk.builtins.dingtalk_events")`。不要先用普通 `import` 导入插件模块。仅配置环境变量不会加载插件。

## 选择事件

| 默认事件 | 类型 | NoneBot 事件名 |
| --- | --- | --- |
| `robot_msg_read` | `RobotMessageReadEvent` | `notice.robot_msg_read` |
| `robot_msg_recall` | `RobotMessageRecallEvent` | `notice.robot_msg_recall` |

用 `on_type(RobotMessageStatusEvent)` 同时处理两者。可用字段包括 `process_query_key`、`open_conversation_id`、`robot_code`、`user_id`、`union_id` 和 `operate_time`，未提供时为 `None`。

`DINGTALK_EVENT_SUBSCRIPTIONS` **替换**默认名单，对所有机器人生效。只收已读通知时设置：

```dotenv
DINGTALK_EVENT_SUBSCRIPTIONS=["robot_msg_read"]
```

插件握手使用 `EVENT:*`，本地只按 `headers.eventType` 精确匹配。名单不能为空，不支持 Glob；从 0.5.0 升级时请移除旧的 `["*"]` 或改为具体事件名。若要减少平台推送量，请同时调整钉钉后台勾选项。

显式列出的其他事件使用 `SubscriptionEvent`，不再提供群管理、酷应用、组织或审批等专用类型。通过 `event.event_type` 区分，`event.data` 保留原始业务数据。`self_id` 来自当前机器人，`event_id`、`corp_id`、`born_time` 来自帧头，不会被业务数据覆盖。缺少事件类型或未选中的事件成功确认后跳过。
