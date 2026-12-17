"""Reply to commands and handle template card callbacks."""

from gettext import gettext as _
import json
from pathlib import Path
from uuid import uuid4

from nonebot.log import logger
from nonebot.params import CommandArg

from nonebot import on_command, on_type
from nonebot.adapters.dingtalk import Bot, Message, MessageEvent
from nonebot.adapters.dingtalk.event import CardCallbackEvent
from nonebot.adapters.dingtalk.message import TemplateCard

ping = on_command("ping")
card = on_command("card")
clicked = on_type(CardCallbackEvent)

CARD_DIR = Path(__file__).resolve().parents[1] / "cards"

# Replace these placeholders with your own DingTalk template IDs.
CARD_TEMPLATES = {
    "notice": "tpl_notice",
    "confirm": "tpl_confirm",
    "incident": "tpl_incident",
}


def load_card_data(name: str) -> dict:
    return json.loads((CARD_DIR / f"{name}.json").read_text(encoding="utf-8"))


@ping.handle()
async def ping_handler() -> None:
    await ping.finish("pong")


@card.handle()
async def send_card(event: MessageEvent, args: Message = CommandArg()) -> None:
    name = args.extract_plain_text().strip()
    template_id = CARD_TEMPLATES.get(name)
    if template_id is None:
        await card.finish(_("用法：/card notice、/card confirm 或 /card incident"))
    await card.finish(
        TemplateCard(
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
    # The adapter already acknowledged the callback before dispatch.
    await bot.update_template_card(
        event.out_track_id,
        {
            "title": _("已处理"),
            "detail": _("操作人：{user_id}").format(user_id=event.sender.id),
            "buttonText": _("已确认"),
        },
    )
