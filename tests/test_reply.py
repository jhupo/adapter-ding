import json
from pathlib import Path
import time

from nonebot.drivers import Response
import pytest

from nonebot.adapters.dingtalk import Adapter, Bot
from nonebot.adapters.dingtalk.config import BotInfo
from nonebot.adapters.dingtalk.event import PrivateMessageEvent
from nonebot.adapters.dingtalk.exception import (
    NetworkFailure,
    ReplyRejected,
    StreamProtocolError,
)
from nonebot.adapters.dingtalk.message import Card, File, Message
from nonebot.adapters.dingtalk.models.robot import Conversation, Sender


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("change", "content", "error"),
    [
        ({"self_id": "other"}, "reply", "different bot"),
        ({"expires_at": 1}, "reply", "expired"),
        ({}, File(download_code="abc"), "text messages only"),
        ({"session_webhook": "https://example.org/test"}, "reply", "Invalid DingTalk"),
    ],
)
async def test_refused_reply(driver_factory, change, content, error):
    driver = driver_factory([])
    bot = Bot(Adapter(driver), BotInfo(client_id="bot", client_secret="test"))
    fields = {
        "self_id": "bot",
        "sender": Sender(id="u"),
        "conversation": Conversation(kind="private"),
        "msg_id": "m",
        "msgtype": "text",
        "message": Message("hi"),
        "mentioned": False,
        "session_webhook": "https://oapi.dingtalk.com/robot/sendBySession?session=test",
        "expires_at": int(time.time() * 1000) + 60000,
    }
    event = PrivateMessageEvent.model_validate(fields | change)
    with pytest.raises(ValueError, match=error):
        await bot.send(event, content)
    assert not driver.http_requests


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (502, b"", NetworkFailure),
        (200, b"bad json", StreamProtocolError),
        (200, b'{"errcode":400}', ReplyRejected),
    ],
)
async def test_reply_errors(driver_factory, monkeypatch, status, body, error):
    driver = driver_factory([])
    bot = Bot(Adapter(driver), BotInfo(client_id="bot", client_secret="test"))

    async def request(setup):
        return Response(status, content=body)

    monkeypatch.setattr(driver, "request", request)
    with pytest.raises(error):
        await bot.call_api(
            "send",
            webhook="https://oapi.dingtalk.com/robot/sendBySession",
            content="hi",
        )


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("kind", "space", "model", "template"),
    [
        ("group", "im_group.cid", "imGroupOpenDeliverModel", "notice"),
        ("private", "im_robot.staff", "imRobotOpenDeliverModel", "incident"),
    ],
)
async def test_card_reply(driver_factory, monkeypatch, kind, space, model, template):
    driver = driver_factory([])
    bot = Bot(Adapter(driver), BotInfo(client_id="bot", client_secret="test"))
    messages = json.loads(
        (
            Path(__file__).parents[1] / "examples/stream_bot/cards" / f"{template}.json"
        ).read_text(encoding="utf-8")
    )
    event = PrivateMessageEvent(
        self_id="bot",
        sender=Sender(id="staff", staff_id="staff"),
        conversation=Conversation(kind=kind, id="cid"),
        msg_id="m",
        msgtype="text",
        message=Message("hi"),
        mentioned=False,
        session_webhook=None,
        expires_at=None,
    )
    ids = []
    tokens = []

    async def request(setup):
        if setup.url.path == "/v1.0/oauth2/accessToken":
            tokens.append(setup.json)
            return Response(200, content=b'{"accessToken":"token","expireIn":7200}')
        assert setup.url.path == "/v1.0/card/ai/instances/createAndDeliver"
        assert setup.headers["x-acs-dingtalk-access-token"] == "token"
        payload = setup.json
        assert payload["openSpaceId"] == f"dtv1.card//{space}"
        assert payload["callbackType"] == "STREAM"
        assert payload[model] == {"robotCode": "bot"}
        assert list(map(json.loads, payload["a2uiMessages"])) == messages
        ids.append(payload["outTrackId"])
        return Response(
            200,
            content=json.dumps(
                {
                    "success": True,
                    "result": {
                        "outTrackId": ids[-1],
                        "deliverResults": [{"success": len(ids) == 1}],
                    },
                }
            ).encode(),
        )

    monkeypatch.setattr(driver, "request", request)
    card = Card(messages, summary="测试")
    receipt = await bot.send(event, card)
    assert receipt["result"]["outTrackId"] == ids[0]
    with pytest.raises(NetworkFailure, match="confirm card delivery"):
        await bot.send(event, Message(card))
    assert len(set(ids)) == 2
    assert tokens == [{"appKey": "bot", "appSecret": "test"}]


@pytest.mark.anyio
@pytest.mark.parametrize("success", [True, False])
async def test_update_card(driver_factory, monkeypatch, success):
    driver = driver_factory([])
    bot = Bot(Adapter(driver), BotInfo(client_id="bot", client_secret="test"))
    msg = {
        "version": "v1.0",
        "updateDataModel": {"surfaceId": "s", "path": "/body", "value": "文字"},
    }

    async def request(setup):
        if setup.url.path == "/v1.0/oauth2/accessToken":
            return Response(200, content=b'{"accessToken":"token","expireIn":7200}')
        assert setup.method == "PUT"
        assert setup.url.path == "/v1.0/card/ai/instances/update"
        assert setup.headers["x-acs-dingtalk-access-token"] == "token"
        assert setup.json["outTrackId"] == "track"
        assert setup.json["outUpdateId"] == "track-1"
        assert setup.json["flowStatus"] == "INPUTTING"
        assert list(map(json.loads, setup.json["a2uiMessages"])) == [msg]
        return Response(200, content=json.dumps({"success": success}).encode())

    monkeypatch.setattr(driver, "request", request)
    update = bot.call_api(
        "update_card",
        out_track_id="track",
        out_update_id="track-1",
        flow_status="INPUTTING",
        messages=[msg],
    )
    if success:
        assert (await update)["success"]
    else:
        with pytest.raises(NetworkFailure, match="confirm the card update"):
            await update
