"""Tests for endpoints message."""

from conftest import json_response
import pytest

from nonebot.adapters.dingtalk.exception import (
    ApiRejected,
    DingTalkProtocolError,
    LegacyApiRejected,
)


@pytest.mark.anyio
async def test_send_message_targets_group_or_users(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory(
        [
            json_response(body={"processQueryKey": "qk-group"}),
            json_response(body={"processQueryKey": "qk-users"}),
        ]
    )
    group_receipt = await bot.send_group_message("conv-1", "sampleText", {"content": "hi"})
    assert group_receipt["processQueryKey"] == "qk-group"
    assert calls[0].method == "POST"
    assert calls[0].url.path == "/v1.0/robot/groupMessages/send"
    assert calls[0].json == {
        "openConversationId": "conv-1",
        "robotCode": "bot",
        "msgKey": "sampleText",
        "msgParam": '{"content": "hi"}',
    }
    assert calls[0].headers["x-acs-dingtalk-access-token"] == "token"

    await bot.send_private_message(["u1", "u2"], "sampleText", '{"content":"hi"}')
    assert calls[1].url.path == "/v1.0/robot/oToMessages/batchSend"
    assert calls[1].json["userIds"] == ["u1", "u2"]
    assert calls[1].json["msgParam"] == '{"content":"hi"}'


@pytest.mark.anyio
async def test_send_message_rejects_bad_targets_and_params(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory([])
    with pytest.raises(ValueError, match="exactly one"):
        await bot.call_api("send_message", msg_key="sampleText", msg_param={})
    with pytest.raises(ValueError, match="1 to 20"):
        await bot.send_private_message([], "sampleText", {})
    with pytest.raises(ValueError, match="1 to 20"):
        await bot.send_private_message([f"u{i}" for i in range(21)], "sampleText", {})
    with pytest.raises(ValueError, match="msg_param"):
        await bot.send_group_message("conv", "sampleText", 42)
    with pytest.raises(ValueError, match="exceeds"):
        await bot.send_group_message("conv", "sampleText", {"c": "x" * 20000})
    assert calls == []


@pytest.mark.anyio
async def test_send_message_receipt_validation(api_factory) -> None:
    _adapter, bot, _calls, _queue = api_factory([json_response(body={})])
    with pytest.raises(DingTalkProtocolError, match="proactive message receipt"):
        await bot.send_group_message("conv", "sampleText", {"content": "x"})

    _adapter, bot, _calls, _queue = api_factory([json_response(body={"invalidStaffIdList": ["bad"]})])
    receipt = await bot.send_private_message(["bad"], "sampleText", {"content": "x"})
    assert receipt["invalidStaffIdList"] == ["bad"]


@pytest.mark.anyio
async def test_query_read_status_paths_and_get_encoding(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory(
        [json_response(body={"sendStatus": 1}), json_response(body={"readUserIds": []})]
    )
    await bot.query_group_message_read_status("conv", "qk/1+2", max_results=50, next_token="n1")
    assert calls[0].url.path == "/v1.0/robot/groupMessages/query"
    assert calls[0].json == {
        "openConversationId": "conv",
        "processQueryKey": "qk/1+2",
        "maxResults": 50,
        "nextToken": "n1",
    }

    await bot.query_private_message_read_status("qk/1+2")
    assert calls[1].method == "GET"
    assert calls[1].url.path == "/v1.0/robot/oToMessages/readStatus"
    assert calls[1].url.query.get("processQueryKey") == "qk/1+2"
    assert "%2F" in str(calls[1].url)


@pytest.mark.anyio
async def test_recall_endpoints_limit_twenty_keys(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory(
        [
            json_response(body={"successResult": ["a"]}),
            json_response(body={"successResult": ["b"]}),
        ]
    )
    await bot.recall_group_messages("conv", ["a", "b"])
    assert calls[0].url.path == "/v1.0/robot/groupMessages/recall"
    assert calls[0].json == {
        "openConversationId": "conv",
        "processQueryKeys": ["a", "b"],
    }
    await bot.recall_private_messages(["b"])
    assert calls[1].url.path == "/v1.0/robot/otoMessages/batchRecall"
    assert calls[1].json == {"processQueryKeys": ["b"]}

    with pytest.raises(ValueError, match="1 to 20"):
        await bot.recall_private_messages([f"k{i}" for i in range(21)])


@pytest.mark.anyio
async def test_ding_send_and_recall(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory(
        [
            json_response(body={"openDingId": "ding-1"}),
            json_response(body={"success": True}),
        ]
    )
    receipt = await bot.send_ding("请处理", ["u1", "u2"])
    assert receipt["openDingId"] == "ding-1"
    assert calls[0].url.path == "/v1.0/robot/ding/send"
    assert calls[0].json == {
        "robotCode": "bot",
        "content": "请处理",
        "receiverUserIds": ["u1", "u2"],
        "remindType": 1,
    }

    await bot.recall_ding("ding-1")
    assert calls[1].url.path == "/v1.0/robot/ding/recall"
    assert calls[1].json == {"robotCode": "bot", "openDingId": "ding-1"}

    with pytest.raises(ValueError, match="1 to 20"):
        await bot.send_ding("x", [f"u{i}" for i in range(21)], remind_type=2)
    with pytest.raises(ValueError, match="remind_type"):
        await bot.send_ding("x", ["u1"], remind_type=9)


@pytest.mark.anyio
async def test_session_webhook_validation_and_errcode(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory(
        [
            json_response(body={"errcode": 0}),
            json_response(body={"errcode": 310000}),
        ]
    )
    await bot.call_api(
        "send",
        webhook="https://oapi.dingtalk.com/robot/sendBySession?session=x",
        payload={"msgtype": "text", "text": {"content": "hi"}},
    )
    assert calls[0].url.host == "oapi.dingtalk.com"

    with pytest.raises(LegacyApiRejected) as exc_info:
        await bot.call_api(
            "send",
            webhook="https://oapi.dingtalk.com/robot/sendBySession?session=x",
            payload={"msgtype": "text", "text": {"content": "hi"}},
        )
    assert exc_info.value.code == 310000

    with pytest.raises(ValueError, match="Invalid DingTalk session webhook"):
        await bot.call_api(
            "send",
            webhook="https://evil.example.com/robot/sendBySession",
            payload={"msgtype": "empty"},
        )
    with pytest.raises(ValueError, match="Invalid DingTalk session webhook"):
        await bot.call_api(
            "send",
            webhook="http://oapi.dingtalk.com/robot/sendBySession",
            payload={"msgtype": "empty"},
        )


@pytest.mark.anyio
async def test_business_error_codes_are_mapped(api_factory) -> None:
    _adapter, bot, _calls, _queue = api_factory(
        [json_response(400, body={"code": "send.too.fast", "message": "slow down"})]
    )
    with pytest.raises(ApiRejected) as exc_info:
        await bot.send_group_message("conv", "sampleText", {"content": "x"})
    assert exc_info.value.code == "send.too.fast"


@pytest.mark.anyio
async def test_robot_group_and_plugin_endpoints(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory(
        [
            json_response(body={"chatbotInstanceVOList": [{"robotCode": "r1"}]}),
            json_response(body={"success": True}),
            json_response(body={"pluginInfoList": []}),
            json_response(body={"success": True}),
        ]
    )
    robots = await bot.query_group_robots("conv")
    assert robots["chatbotInstanceVOList"][0]["robotCode"] == "r1"
    assert calls[0].url.path == "/v1.0/robot/groups/robots/query"

    await bot.set_robot_plugins([{"name": "入口", "icon": "https://x/i.png"}])
    assert calls[1].url.path == "/v1.0/robot/plugins/set"
    assert calls[1].json == {"pluginInfoList": [{"name": "入口", "icon": "https://x/i.png"}]}

    await bot.query_robot_plugins()
    assert calls[2].url.path == "/v1.0/robot/plugins/query"
    await bot.clear_robot_plugins()
    assert calls[3].url.path == "/v1.0/robot/plugins/clear"

    with pytest.raises(ValueError, match="plugin_info_list"):
        await bot.set_robot_plugins(["nope"])


@pytest.mark.anyio
async def test_token_is_fetched_and_cached(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory([json_response(body={"accessToken": "tk", "expireIn": 7200})])
    bot._token = None
    bot._token_expires = 0.0
    assert await bot.get_access_token() == "tk"
    assert await bot.get_access_token() == "tk"
    assert len(calls) == 1
    assert calls[0].url.path == "/v1.0/oauth2/accessToken"
    assert calls[0].json == {"appKey": "bot", "appSecret": "secret"}

    _adapter, bad_bot, _calls, _queue = api_factory([json_response(body={"expireIn": 7200})])
    bad_bot._token = None
    with pytest.raises(DingTalkProtocolError, match="access token"):
        await bad_bot.get_access_token()


@pytest.mark.anyio
async def test_id_sequences_reject_bare_strings_before_requests(api_factory):
    _, bot, calls, _ = api_factory([])
    with pytest.raises(ValueError, match="user_ids"):
        await bot.send_private_message("123", "key", {})
    with pytest.raises(ValueError, match="process_query_keys"):
        await bot.recall_group_messages("g", "123")
    with pytest.raises(ValueError, match="process_query_keys"):
        await bot.recall_private_messages("123")
    with pytest.raises(ValueError, match="receiver_user_ids"):
        await bot.send_ding("body", "123")
    with pytest.raises(ValueError, match="user_ids"):
        await bot.send_file(b"x", user_ids="123")
    with pytest.raises(ValueError, match="group_id"):
        await bot.send_video(b"x", duration=5, group_id=" ")
    assert not calls


@pytest.mark.anyio
@pytest.mark.parametrize("code", ["0", None, False, 0.0])
async def test_invalid_legacy_errcode(api_factory, code):
    _, bot, _, _ = api_factory([json_response(body={"errcode": code})])
    with pytest.raises(DingTalkProtocolError, match="receipt"):
        await bot.upload_media(b"x", "a.txt")


@pytest.mark.anyio
async def test_api_error_details_and_utf8_limit(api_factory):
    from nonebot.drivers import Response

    from nonebot.adapters.dingtalk.exception import NetworkFailure

    _, bot, calls, _ = api_factory(
        [
            json_response(
                403,
                {"code": "denied", "accessdenieddetail": {"requiredScopes": ["robot.read"]}, "message": "unrelated"},
            ),
            Response(502, content=b"not JSON"),
        ]
    )
    with pytest.raises(NetworkFailure, match=r"denied, robot\.read") as error:
        await bot.send_group_message("g", "key", "中" * 5000)
    assert "unrelated" not in str(error.value)
    with pytest.raises(ValueError, match="15000"):
        await bot.send_group_message("g", "key", "中" * 5001)
    with pytest.raises(NetworkFailure, match="502"):
        await bot.send_group_message("g", "key", {})
    assert len(calls) == 2
