"""Example handlers for messages and card clicks."""

import json
from pathlib import Path

from nonebot.log import logger
from nonebot.params import CommandArg

from nonebot import on_command, on_type
from nonebot.adapters.dingtalk.event import CardCallbackEvent, MessageEvent
from nonebot.adapters.dingtalk.message import Card, Message

ping = on_command("ping")
card = on_command("card")
card_dir = Path(__file__).resolve().parents[1] / "cards"
cards = {
    name: Card(
        json.loads((card_dir / f"{name}.json").read_text(encoding="utf-8")),
        summary=summary,
        flow_status="FINISH" if name == "notice" else "CONFIRMING",
        annotations=[{"surfaceId": name, "componentId": "title", "type": "artifact"}],
    )
    for name, summary in (
        ("notice", "维护通知"),
        ("confirm", "发布确认"),
        ("incident", "问题登记"),
    )
}


@ping.handle()
async def ping_handler(event: MessageEvent) -> None:
    await ping.finish("pong")


@on_type(CardCallbackEvent).handle()
async def clicked(event: CardCallbackEvent) -> None:
    if event.action_name == "confirm_release":
        logger.info(
            "Release acknowledged by {} on card {}", event.sender.id, event.out_track_id
        )
        return
    if event.action_name != "submit_incident":
        return
    form = event.context.get("form")
    if isinstance(form, dict):
        logger.info(
            "Incident submitted by {} on card {}", event.sender.id, event.out_track_id
        )


@card.handle()
async def send_card(event: MessageEvent, args: Message = CommandArg()) -> None:
    selected = cards.get(args.extract_plain_text().strip())
    if selected is None:
        await card.finish("用法：/card notice、/card confirm 或 /card incident")
    await card.finish(selected)
