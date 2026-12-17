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
# Load application plugins here.
nonebot.run()
```

可选配置项：

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `dingtalk_language` | `zh-CN` | Stream 日志和内置插件说明的语言，可选 `en-US`；不翻译业务消息 |
| `dingtalk_max_download_bytes` | `52428800` | `bot.download_file()` 未显式传 `max_bytes` 时的下载上限 |
| `dingtalk_request_timeout` | `30.0` | 开放平台 HTTP 请求超时（秒） |

## 处理和回复

```python
from nonebot import on_command
from nonebot.adapters.dingtalk import MessageEvent

ping = on_command("ping")


@ping.handle()
async def reply(event: MessageEvent) -> None:
    await ping.finish("pong")
```

`event.sender` 暴露调用人 ID、staffId、unionId、显示名与内外身份。群名取自 `event.conversation.name`。使用 `(bot.self_id, event.get_session_id())` 可以按机器人和用户会话聚合消息；需要按群聚合时使用 `(bot.self_id, event.conversation.id)`。

消息段包括 `Text`、`Markdown`、`At`、`TemplateCard`、`Link`、`ActionCard`、`FeedCard`、`Empty`、`Image`、`File`、`Audio`、`Video`、`Unknown`，均可从 `nonebot.adapters.dingtalk.message` 导入。附件段的 `download_code`、`name`、`size` 携带平台给出的引用与元数据。

会话回复（`bot.send`）支持文本、Markdown、@人、链接、actionCard、feedCard 与 empty；图片、文件、音频和视频单独回复时自动走主动发送，本地媒体先上传，已有媒体 ID 直接使用。`bot.send(event, message, at_sender=True)` 会追加 @发送者。`sessionWebhook` 缺失或过期时抛错，不回退主动发送。

## 可选：订阅消息已读与撤回

默认只接收机器人消息和模板卡片回调。已读查询、主动撤回不需要插件。要接收异步通知，在注册适配器后、运行前加载随包提供的插件：

```python
nonebot.load_plugin("nonebot.adapters.dingtalk.builtins.dingtalk_events")
```

插件默认只分发 `robot_msg_read`、`robot_msg_recall`。还需在钉钉后台开通对应事件。配置、类型导入与迁移见[事件订阅](docs/05-events.md)。

## 发送模板卡片

适配器只实现新版卡片平台的模板卡片：创建并投放、卡片实例更新。

```python
from uuid import uuid4

from nonebot.adapters.dingtalk.message import TemplateCard

await matcher.send(
    TemplateCard(
        "卡片模板 ID",
        uuid4().hex,
        card_data={"title": "维护通知", "detail": "周三 20:00 更新"},
    )
)
```

- 卡片模板在钉钉卡片平台创建，`card_data` 是模板变量字典。
- 群聊使用 `dtv1.card//IM_GROUP.{openConversationId}`，私聊使用 `dtv1.card//IM_ROBOT.{staffId}`，适配器按事件会话自动选择。
- 回调固定走 Stream：创建请求固定带 `callbackType: "STREAM"`，不需要注册公网回调地址，适配器不提供 HTTP 回调模式。
- 投递失败项会抛出 `CardDeliveryError`，`error.failures` 是失败明细。

### 接收按钮和表单

按钮点击与表单提交经 Stream 回到 `CardCallbackEvent`：`event.out_track_id` 定位卡片，`event.sender.id` 是操作者，`event.action_ids` 与 `event.params` 是回调里 `cardPrivateData` 的动作 ID 与附加参数，`event.content` 是完整回调内容。

卡片回调只回空 ACK `{}`，不回传内联卡片内容（回调超时仅 2s）。ACK 在分发前就已发出，所以在处理器里直接调用更新接口不会拖慢 ACK：

```python
await bot.update_template_card(event.out_track_id, {"title": "已处理"})
```

详见 [模板卡片](docs/04-template-cards.md)。

## 机器人能力范围

| 能力 | 当前实现 |
| --- | --- |
| 接收对话 | 机器人私聊与群聊 @ 消息，解析文本、富文本与附件引用，补齐 `createAt`/`senderPlatform`/`robotCode`/`senderUnionId`/`atUsers[].staffId\|unionId`，并识别调用量超量（`errorCode 20001`）。[接收消息](https://open.dingtalk.com/document/development/receive-message) |
| 会话回复 | 文本、Markdown、@人、link、actionCard、feedCard、empty；出站媒体自动改走主动发送 |
| 事件 | 机器人消息与卡片回调；可选插件提供已读和撤回通知 |
| 主动发送 | 群聊、1–20 个 staffId 的批量单聊；文本、Markdown、link、actionCard、语音、视频、文件、图片模板。[消息模板](https://open.dingtalk.com/document/development/robot-message-type) |
| 消息管理 | 群聊/单聊已读查询与撤回、DING 发送与撤回。[机器人 API 清单](https://open.dingtalk.com/document/development/robot-overview) |
| 媒体 | 上传（文件/图片/语音/视频，token 失效时用 `gettoken` 回退重试一次）、受限流式下载到内存或落盘 |
| 卡片 | 新版模板卡片：创建投放、实例更新；按钮与表单经 Stream 回传 |

接口签名与限制见 [机器人接口](docs/03-robot-endpoints.md)。可运行示例位于 `examples/stream_bot`：进入该目录，按 `.env.example` 配置凭据，在已安装适配器的环境中运行 `python main.py`。

### 主动发送

```python
from pathlib import Path

from nonebot.adapters.dingtalk.message import File, Image, Text

receipt = await bot.send_group_message("openConversationId", Text("处理完成"))
await bot.send_group_message("openConversationId", File(Path("report.csv")))
await bot.send_private_message(["staffId"], Image("https://example.com/status.png"))
```

单聊使用 `bot.send_private_message(["staffId"], ...)`。批量单聊应检查回执中的 `invalidStaffIdList` 与 `flowControlledStaffIdList`，逐个判断无效或被限流的接收人，避免重发给已成功的成员。消息标识见 `processQueryKey`。[群聊发送](https://open.dingtalk.com/document/development/the-robot-sends-a-group-message) · [批量单聊](https://open.dingtalk.com/document/development/chatbots-send-one-on-one-chat-messages-in-batches)

## 从 0.5.1 升级到 0.5.2

- 从 `nonebot.adapters.dingtalk.message` 直接导入并构造消息段，如 `At("staffId")`、`TemplateCard(...)`。删除 `MessageSegment.*()` 工厂，`Message.template("{uid:at}")` 等单值模板仍然可用。
- 原来的 `send_link`、`send_action_card`、`send_image`、`send_file`、`send_audio`、`send_video` 改为向群聊或私聊方法传入对应消息段。`filename` 改为段的 `name`。本地文件请使用 `Path`，字符串表示已有媒体 ID 或图片 URL。
- 群聊、私聊方法不再接收 `msg_key, msg_param`。自定义模板可用 `bot.call_api("send_message", group_id="g", msg_key="...", msg_param={...})`。`send_message` 钩子处理新入口时读取 `message`，此时尚未上传附件。
- 如持久化了旧出站附件段，需将 `content`、`path`、`media_id` 或 `url` 转为 `source`，其中本地路径应恢复为 `Path`。入站附件仍使用 `download_code`。详见[机器人接口](docs/03-robot-endpoints.md)。

## 从 0.4.x 升级到 0.5.0

本次直接更名，不提供旧名称别名。下表中的类名在各自原模块中替换。

| 0.4.x | 0.5.0 |
| --- | --- |
| `BotInfo`、`bot.info`、`Bot(adapter, config=...)` | `BotConfig`、`bot.bot_config`、`Bot(adapter, bot_config=...)` |
| `Card`、`MessageSegment.card()` | `TemplateCard`、`MessageSegment.template_card()`；段类型仍为 `card` |
| `GROUP_MEMBER` | `INTERNAL`，判断同组织身份，私聊也可能满足 |
| `ReplyRejected`、`StreamProtocolError` | `LegacyApiRejected`、`DingTalkProtocolError` |
| `bot.access_token()` | `bot.get_access_token()` |
| `bot.query_group_message_read()`、`bot.query_private_message_read()` | `bot.query_group_message_read_status()`、`bot.query_private_message_read_status()` |
| `bot.get_file_url()`、`bot.download_file_to()` | `bot.get_file_download_url()`、`bot.download_file_to_path()`；相应的 `call_api` 名称和钩子过滤条件也要替换 |
| `RobotCallback.sender()`、`TemplateCardCallback.conversation()` | `RobotMessageCallback.to_sender()`、`TemplateCardCallback.to_conversation()` |
| `DedupeRing.seen_or_record()` | `DeduplicationCache.check_and_record()` |

仅响应同组织的群消息时，使用 `on_type(GroupMessageEvent, permission=INTERNAL)`。不要对两个 NoneBot `Permission` 使用 `&`。

- 单个收件人也要传 `['staffId']`。私聊、撤回和 DING 不接受字符串代替 ID 序列。
- 文本、至多一段 Markdown 和提及可以组合。链接、卡片、空回复、出站文件或图片必须单独发送，不能再附加提及。
- `ActionCard` 的按钮在段内保存为标题和 URL 对，单跳时为 `None`。如持久化了 0.4.x 的 `data`，升级前将非空 `buttons` 转为 `[(item["title"], item["actionURL"]) for item in buttons]`，单跳的空列表改为 `None`。平台请求体不变。
- 下载未收到任何响应块时抛 `NetworkFailure`，不替换目标文件。`max_bytes=0` 表示不限制，负值无效；`chunk_size` 必须为正整数。

## BREAKING CHANGES（0.4.0）

- **卡片只支持新版模板卡片**：删除 AI/A2UI 卡片（`/v1.0/card/ai/instances/*`、`a2uiMessages`、`a2uiAnnotations`、`flowStatus`），删除 `bot.send_card()`、`bot.update_card()`、`call_api("send_card")`、`call_api("update_card")` 与旧的 `Card(messages, summary=..., annotations=..., flow_status=...)` 签名。新签名：`MessageSegment.card(card_template_id, out_track_id, *, card_data, private_data)`，更新用 `bot.update_template_card()`。
- **不搞 HTTP 推送**：事件订阅与卡片回调都只走 Stream。删除 `bot.register_card_callbacks()`、`call_api("register_card_callbacks")` 与 `POST /v1.0/card/callbacks/register`，`create_template_card()` 与 `Card` 段不再接受 `callback_type`/`callback_route_key`。
- **`CardCallbackEvent` 字段重写**：`action_name`、`context` 移除，改为 `action_ids`、`params`、`content`；事件类型为 `notice`。
- **内部实现下沉到 `internal/`**：`models/payload.py` 删除，协议与连接迁到 `internal/protocol.py`、`internal/stream.py`，接口处理器迁到 `internal/endpoints/`。`Adapter` 不再暴露 `request_json()` 与 `_api_*` 方法。
- **Stream 协议修正**：校验 `specVersion`；CALLBACK ACK 的 data 由 `{"response": null}` 改为 `{}`；未知 topic 回 404（原先 500）；先 ACK 再去重与分发；去重键按帧类型区分；握手带 `localIp` 。
- **新增异常**：`ApiRejected`（新网关业务错误码）、`CardDeliveryError`（卡片投放失败项）。
- **消息段与回复面扩展**：新增 `Link`、`ActionCard`、`FeedCard`、`Empty` 段；`bot.send()` 去掉 `at_all` 参数，保留 `at_sender`。

## 文档

- [Stream 协议与收发流程](docs/02-stream-protocol-and-flows.md)
- [机器人接口](docs/03-robot-endpoints.md)
- [模板卡片](docs/04-template-cards.md)
- [事件订阅](docs/05-events.md)
