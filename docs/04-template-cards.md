# 模板卡片

适配器只实现新版卡片平台的模板卡片，不支持 AI/A2UI 卡片与旧版互动卡片。接口处理器在 `internal/endpoints/card.py`。

## 两个接口

| Bot 方法 | 路径 | 说明 |
| --- | --- | --- |
| `create_template_card(card_template_id, out_track_id, open_space_id, *, card_data=None, private_data=None, im_group_open_deliver_model=None, im_robot_open_deliver_model=None, user_id_type=1)` | `POST /v1.0/card/instances/createAndDeliver` | 创建并投放卡片实例 |
| `update_template_card(out_track_id, card_data, *, private_data=None, card_update_options=None, user_id_type=None)` | `PUT /v1.0/card/instances` | 更新卡片实例 |

## 参数约束

- `open_space_id` 必须以 `dtv1.card//` 开头，可用 `;` 分隔多个场域；每个场域形如 `IM_GROUP.{openConversationId}`、`IM_ROBOT.{staffId}` 或 `IM_SINGLE.{staffId}`。
- `card_data` 是模板变量字典。适配器构造 `cardData.cardParamMap`，字符串原样传递，其他变量值编码为 JSON 字符串。
- `private_data` 按用户 ID 提供变量，例如 `{"u1": {"title": "仅自己可见"}}`，创建和更新均发送 `privateData.u1.cardParamMap`。`cardData` 与 `privateData` 各限 256 KiB。
- `card_update_options` 是布尔选项字典，如 `{"updateCardDataByKey": True}`。这些参数不接受预先序列化的字符串。字段结构见[官方 SDK](https://github.com/alibabacloud-go/dingtalk/blob/master/card_1_0/client.go) 的 `CreateAndDeliverRequest` 和 `UpdateCardRequest`。
- 回调固定走 Stream：创建请求固定带 `callbackType: "STREAM"`，不需要注册公网回调地址，也不提供 HTTP 回调模式。
- `im_group_open_deliver_model` 要求场域含 `IM_GROUP`；`im_robot_open_deliver_model` 要求场域含 `IM_ROBOT` 或 `IM_SINGLE`。
- 回执必须含 `result.deliverResults`；存在 `success != true` 的项时抛 `CardDeliveryError`，`error.failures` 为失败明细。

## 在会话中发送

`bot.send()` 遇到单个 `TemplateCard` 段时自动创建投放：群聊使用 `dtv1.card//IM_GROUP.{conversation.id}` + `imGroupOpenDeliverModel`，私聊使用 `dtv1.card//IM_ROBOT.{sender.staff_id}` + `imRobotOpenDeliverModel`，`robotCode` 取当前机器人。卡片必须单独发送，与其他段混用会抛错。

```python
from uuid import uuid4

from nonebot.adapters.dingtalk import MessageSegment

await matcher.send(
    MessageSegment.template_card(
        "卡片模板 ID",
        uuid4().hex,
        card_data={"title": "维护通知", "detail": "周三 20:00 更新"},
    )
)
```

也可以直接调用接口投递到任意场域：

```python
await bot.create_template_card(
    "卡片模板 ID",
    out_track_id,
    f"dtv1.card//IM_GROUP.{open_conversation_id}",
    card_data={"title": "公告"},
    im_group_open_deliver_model={"robotCode": bot.self_id},
)
```

## 回调

缺失的 `content` 和 `params` 默认为空对象；显式传入时必须是对象或可解码为对象的 JSON 字符串。损坏的回调记录为解析失败，不再派发空参数事件。

按钮点击与表单提交经 Stream topic `/v1.0/card/instances/callback` 回到 `CardCallbackEvent`：

| 字段 | 来源 |
| --- | --- |
| `out_track_id` | `outTrackId` |
| `corp_id` | `corpId` |
| `sender.id` | `userId` |
| `conversation` | 由 `openSpaceId` 推导（群 / 私聊 / unknown） |
| `action_ids` | `content.cardPrivateData.actionIds` |
| `params` | `content.cardPrivateData.params` |
| `content` | 回调的 `content`（JSON 字符串已二次解析） |

适配器对卡片回调**只回空 ACK `{}`**，不回传内联卡片内容（回调超时仅 2s）。ACK 在分发前就已发出，所以处理器里直接调用更新接口不会拖慢 ACK：

```python
from nonebot import on_type
from nonebot.adapters.dingtalk import Bot
from nonebot.adapters.dingtalk.event import CardCallbackEvent


@on_type(CardCallbackEvent).handle()
async def clicked(bot: Bot, event: CardCallbackEvent) -> None:
    if "confirm" in event.action_ids:
        await bot.update_template_card(event.out_track_id, {"title": "已确认"})
```

幂等键为 `{topic}:{headers.messageId}:{outTrackId}`，重复投递在去重窗口内只派发一次。
