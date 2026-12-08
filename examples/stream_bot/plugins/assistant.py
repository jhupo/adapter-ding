"""示例：消息回复与新版卡片平台模板卡片的创建、更新与回调处理。"""

import json
from pathlib import Path
from uuid import uuid4

from nonebot.log import logger
from nonebot.params import CommandArg

from nonebot import on_command, on_type
from nonebot.adapters.dingtalk import Bot, Message, MessageEvent, MessageSegment
from nonebot.adapters.dingtalk.event import CardCallbackEvent

ping = on_command("ping")
card = on_command("card")
clicked = on_type(CardCallbackEvent)

card_dir = Path(__file__).resolve().parents[1] / "cards"

# 换成你在钉钉卡片平台上创建的真实模板 ID。
CARD_TEMPLATES = {
    "notice": "tpl_notice",
    "confirm": "tpl_confirm",
    "incident": "tpl_incident",
}


def load_card_data(name: str) -> dict:
    return json.loads((card_dir / f"{name}.json").read_text(encoding="utf-8"))


@ping.handle()
async def ping_handler() -> None:
    await ping.finish("pong")


@card.handle()
async def send_card(event: MessageEvent, args: Message = CommandArg()) -> None:
    name = args.extract_plain_text().strip()
    template_id = CARD_TEMPLATES.get(name)
    if template_id is None:
        await card.finish("用法：/card notice、/card confirm 或 /card incident")
    await card.finish(
        MessageSegment.card(
            template_id,
            uuid4().hex,
            card_data=load_card_data(name),
        )
    )


@clicked.handle()
async def handle_click(bot: Bot, event: CardCallbackEvent) -> None:
    logger.info(
        "Card {} clicked by {}: actions={} params={}",
        event.out_track_id,
        event.sender.id,
        event.action_ids,
        event.params,
    )
    # 适配器在分发前已回空 ACK，这里直接调用更新接口不会拖慢回调超时。
    await bot.update_template_card(
        event.out_track_id,
        {
            "title": "已处理",
            "detail": f"操作人：{event.sender.id}",
            "buttonText": "已确认",
        },
    )
