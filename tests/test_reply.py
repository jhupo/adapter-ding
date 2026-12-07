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
    ("target", "path", "wire_target"),
    [
        ({"group_id": "cid"}, "groupMessages/send", {"openConversationId": "cid"}),
        ({"user_ids": ["a", "b"]}, "oToMessages/batchSend", {"userIds": ["a", "b"]}),
    ],
)
async def test_proactive_delivery(
    driver_factory, monkeypatch, target, path, wire_target
):
    driver = driver_factory([])
    bot = Bot(Adapter(driver), BotInfo(client_id="bot", client_secret="test"))
    reply = {"processQueryKey": "sent"}
    if "user_ids" in target:
        reply["invalidStaffIdList"] = ["b"]

    async def request(setup):
        if setup.url.path.endswith("/accessToken"):
            return Response(200, content=b'{"accessToken":"token","expireIn":7200}')
        assert setup.url.path == f"/v1.0/robot/{path}"
        assert setup.headers["x-acs-dingtalk-access-token"] == "token"
        assert setup.json == {
            **wire_target,
            "robotCode": "bot",
            "msgKey": "sampleText",
            "msgParam": json.dumps({"content": "hi"}),
        }
        return Response(200, content=json.dumps(reply).encode())

    monkeypatch.setattr(driver, "request", request)
    assert (
        await bot.call_api(
            "send_message", **target, msg_key="sampleText", msg_param={"content": "hi"}
        )
        == reply
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "target",
    [
        {},
        {"user_ids": "u"},
        {"user_ids": []},
        {"user_ids": ["a"] * 21},
        {"group_id": "g", "user_ids": ["u"]},
    ],
)
async def test_invalid_proactive_target(driver_factory, target):
    driver = driver_factory([])
    bot = Bot(Adapter(driver), BotInfo(client_id="bot", client_secret="test"))
    with pytest.raises(ValueError, match="user_ids"):
        await bot.call_api(
            "send_message", **target, msg_key="sampleText", msg_param={"content": "hi"}
        )
    assert not driver.http_requests


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("target", "receipt", "valid"),
    [
        ({"user_ids": ["u"]}, {"flowControlledStaffIdList": ["u"]}, True),
        ({"user_ids": ["u"]}, {}, False),
        ({"group_id": "g"}, {"invalidStaffIdList": ["u"]}, False),
        ({"group_id": "g"}, {"processQueryKey": 1}, False),
    ],
)
async def test_proactive_receipt(driver_factory, monkeypatch, target, receipt, valid):
    driver = driver_factory([])
    bot = Bot(Adapter(driver), BotInfo(client_id="bot", client_secret="test"))

    async def request(setup):
        if setup.url.path.endswith("/accessToken"):
            return Response(200, content=b'{"accessToken":"token","expireIn":7200}')
        return Response(200, content=json.dumps(receipt).encode())

    monkeypatch.setattr(driver, "request", request)
    result = bot.call_api(
        "send_message", **target, msg_key="sampleText", msg_param={"content": "hi"}
    )
    if valid:
        assert await result == receipt
    else:
        with pytest.raises(StreamProtocolError, match="receipt"):
            await result


def test_missing_scope_diagnostics():
    body = {
        "code": "Forbidden.AccessDenied.AccessTokenPermissionDenied",
        "accessdenieddetail": {"requiredScopes": ["AICard.Instance.Write"]},
        "message": "sensitive detail",
    }
    error = NetworkFailure.from_response(
        "/v1.0/card", Response(403, content=json.dumps(body).encode())
    )
    assert body["code"] in str(error)
    assert "AICard.Instance.Write" in str(error)
    assert "sensitive detail" not in str(error)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("change", "content", "error"),
    [
        ({"self_id": "other"}, "reply", "different bot"),
        ({"expires_at": 1}, "reply", "expired"),
        ({}, File(download_code="abc"), "support text, markdown, and @mention"),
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
                        **({"outTrackId": ids[-1]} if len(ids) < 3 else {}),
                        "deliverResults": [{"success": len(ids) != 2}],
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
    with pytest.raises(StreamProtocolError, match="outTrackId"):
        await bot.send(event, card)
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
