# nonebot-adapter-dingtalk

适用于 NoneBot2 的钉钉 Stream 机器人适配器。支持 Python 3.11–3.14、NoneBot2 2.5 和 Pydantic 2。每个机器人使用独立的 WebSocket 连接。

## 接入

在仓库根目录运行 `python -m pip install ".[httpx]"`。在宿主项目的 `.env` 或进程环境变量中设置机器人列表：

```dotenv
DINGTALK_BOTS=[{"DINGTALK_CLIENT_ID":"ding_example","DINGTALK_SECRET":"example-secret"}]
```

```python
import nonebot
from nonebot.adapters.dingtalk import Adapter

nonebot.init(driver="~httpx+~websockets")
nonebot.get_driver().register_adapter(Adapter)
# 在此加载项目的业务插件
nonebot.run()
```

## 处理和回复

```python
from nonebot import on_command
from nonebot.adapters.dingtalk.event import MessageEvent

ping = on_command("ping")


@ping.handle()
async def reply(event: MessageEvent) -> None:
    await ping.finish("pong")
```

`event.sender` 暴露调用人 ID、显示名及回调提供的身份。群名取自 `event.conversation.name`。使用 `(bot.self_id, event.get_session_id())` 可以按机器人和用户会话聚合消息。需要按群聚合时使用 `(bot.self_id, event.conversation.id)`。

文本、图片、文件、音频、视频分别表示为 `Text`、`Image`、`File`、`Audio`、`Video` 消息段，均可从 `nonebot.adapters.dingtalk.message` 导入。附件段的 `download_code` 和 `data` 携带平台给出的引用和元数据。群聊和私聊支持文本回复。

## 订阅开放平台事件

1. 在钉钉开发者后台打开目标应用，在「开发配置 → 事件订阅」选择「Stream 模式推送」。
2. 启动已配置该应用凭据的适配器，在后台点击「已完成接入，验证连接通道」并保存。
3. 在事件订阅列表中勾选业务需要的机器人事件，按该事件的要求开通权限。Stream 握手中的 `EVENT / *` 接收平台为此应用推送的已订阅事件。配置步骤见[钉钉事件推送文档](https://open.dingtalk.com/document/development/configure-stream-push)。

插件使用 `on_type(SubscriptionEvent)` 接收通知，按后台事件标识 `event.event_type` 选择业务处理逻辑。`event.data` 保留该事件的业务字段，`event.event_id` 可用于业务幂等。

```python
from nonebot import on_type
from nonebot.log import logger
from nonebot.adapters.dingtalk.event import SubscriptionEvent


@on_type(SubscriptionEvent).handle()
async def subscribed(event: SubscriptionEvent) -> None:
    logger.info("收到钉钉事件 {}，事件 ID {}", event.event_type, event.event_id)
```

## 定义和发送 A2UI 卡片

在钉钉开放平台为应用开通 `AICard.Instance.Write` 权限，群聊中还需将机器人加入群。启动示例机器人后，私聊发送以下命令，或在群里 @机器人后发送。

| 命令 | JSON 定义 | 可以修改的内容 |
| --- | --- | --- |
| `/card notice` | [维护通知](examples/stream_bot/cards/notice.json) | 在数据模型中修改标题和正文 |
| `/card confirm` | [发布确认](examples/stream_bot/cards/confirm.json) | 修改发布说明，按钮点击触发 `confirm_release` |
| `/card incident` | [问题登记](examples/stream_bot/cards/incident.json) | 两个输入框绑定到 `/form`，提交时校验标题并触发 `submit_incident` |

每份 JSON 是一个有序数组。`createSurface` 声明画布，`updateDataModel` 写入业务数据，`updateComponents` 从 `id="root"` 定义布局。三条消息共用一个 `surfaceId`。组件通过 `{"path": "/title"}` 读取字段，按钮通过 `action.event.name` 指定回调动作。

插件把解析后的数组交给 `Card`，然后调用当前 matcher 的 `send` 或 `finish`。例如在 [示例插件](examples/stream_bot/plugins/assistant.py) 中发送维护通知：

```python
from nonebot.adapters.dingtalk.message import Card

# messages 是 notice.json 经 json.loads() 读取的数组。
await matcher.send(
    Card(
        messages,
        summary="维护通知",
        annotations=[
            {"surfaceId": "notice", "componentId": "title", "type": "artifact"}
        ],
    )
)
```

`summary` 是降级展示文案，`annotations` 标记卡片完成后在会话中展示的内容组件。每次调用发送一张完整卡片。适配器使用当前机器人的凭据和事件目标投递，群聊取会话 ID，私聊需要回调里的 `senderStaffId`。投递成功后可从 `matcher.send()` 返回的回执读取 `receipt["result"]["outTrackId"]`。协议细节见钉钉的[JSON 构建卡片](https://open.dingtalk.com/document/development/json-build-card)和[机器人发送卡片](https://open.dingtalk.com/document/development/robot-send-aicard)。

### 接收按钮和表单

适配器创建卡片时设置 `callbackType="STREAM"`。插件用 `on_type(CardCallbackEvent)` 接收点击，通过 `event.out_track_id` 定位卡片，`event.sender.id` 取得操作者。钉钉文档中的按钮 ID 和附加参数分别保存在 `event.action_ids` 和 `event.params`。A2UI 按钮的命名动作位于 `content.a2uiEvent.action`。插件从 `event.action_name` 读取动作名，从 `event.context` 读取按钮提交的业务数据。完整内容见 `event.content`。[官方卡片回调文档](https://open.dingtalk.com/document/development/event-callback-card)

## 机器人能力范围

| 能力 | 当前实现 |
| --- | --- |
| 接收对话 | 接收机器人私聊及群聊 @ 消息，解析文本、富文本与附件引用。钉钉的群聊 @ 场景不推送语音、文件、视频。[接收消息](https://open.dingtalk.com/document/development/receive-message) |
| 会话回复 | 在消息 matcher 中发送文本、创建并投递 A2UI 卡片。 |
| 事件 | 机器人消息和卡片操作分别派发到对应的事件类。开放平台推送的订阅事件统一派发为 `SubscriptionEvent`，具体字段由钉钉对应事件定义。 |
| 主动发送 | 支持群聊、一次 1–20 个 staffId 的单聊模板投递。可使用 Markdown、图片 URL 或已有 mediaId 等官方模板参数。[消息模板](https://open.dingtalk.com/document/development/robot-message-type) |
| 消息管理 | 已读查询、消息撤回、DING 尚未实现。附件上传、下载由业务方处理。[机器人 API 清单](https://open.dingtalk.com/document/development/robot-overview) |
| 已投递卡片 | 支持接收点击。使用 `bot.call_api("update_card", out_track_id=..., out_update_id=..., messages=..., flow_status=...)` 更新内容。流文字逐次更新数据模型，状态从 `INPUTTING` 推进至 `FINISH`。重试同一次更新时复用更新 ID 和请求内容。[机器人更新卡片](https://open.dingtalk.com/document/development/robot-update-aicard) |

可运行示例位于 `examples/stream_bot`。进入该目录，按 `.env.example` 配置凭据，在已安装适配器的环境中运行 `python main.py`。

### 主动发送

```python
receipt = await bot.call_api(
    "send_message",
    user_ids=["接收人的 staffId"],
    msg_key="sampleText",
    msg_param={"content": "处理完成"},
)
```

群聊使用 `group_id=openConversationId` 替代 `user_ids`。批量单聊应检查回执中的 `invalidStaffIdList` 和 `flowControlledStaffIdList`，逐个判断无效或被限流的接收人，避免重发给已成功的成员。消息标识见 `processQueryKey`。[群聊发送](https://open.dingtalk.com/document/development/the-robot-sends-a-group-message) · [批量单聊](https://open.dingtalk.com/document/development/chatbots-send-one-on-one-chat-messages-in-batches)
