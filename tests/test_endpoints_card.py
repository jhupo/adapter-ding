"""模板卡片接口处理器：参数校验与投放回执。"""

from conftest import json_response
import pytest

from nonebot.adapters.dingtalk.exception import (
    CardDeliveryError,
    StreamProtocolError,
)

DELIVER_OK = {
    "success": True,
    "result": {
        "outTrackId": "track-1",
        "deliverResults": [{"success": True, "spaceId": "IM_GROUP.conv"}],
    },
}


@pytest.mark.anyio
async def test_create_template_card_body(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory([json_response(body=DELIVER_OK)])
    receipt = await bot.create_template_card(
        "tpl-1",
        "track-1",
        "dtv1.card//IM_GROUP.conv",
        card_data={"title": "公告"},
        private_data={"uid": "u1"},
        im_group_open_deliver_model={"robotCode": "bot"},
    )
    assert receipt["result"]["outTrackId"] == "track-1"
    assert calls[0].method == "POST"
    assert calls[0].url.path == "/v1.0/card/instances/createAndDeliver"
    assert calls[0].json == {
        "cardTemplateId": "tpl-1",
        "outTrackId": "track-1",
        "openSpaceId": "dtv1.card//IM_GROUP.conv",
        "callbackType": "STREAM",
        "userIdType": 1,
        "cardData": '{"title": "公告"}',
        "privateData": '{"uid": "u1"}',
        "imGroupOpenDeliverModel": {"robotCode": "bot"},
    }


@pytest.mark.anyio
async def test_create_template_card_validates_open_space_and_models(
    api_factory,
) -> None:
    _adapter, bot, calls, _queue = api_factory([])
    with pytest.raises(ValueError, match="must start with"):
        await bot.create_template_card("tpl", "track", "IM_GROUP.conv")
    with pytest.raises(ValueError, match="Invalid open_space_id space"):
        await bot.create_template_card("tpl", "track", "dtv1.card//IM_GROUP")
    with pytest.raises(ValueError, match="requires an IM_GROUP"):
        await bot.create_template_card(
            "tpl", "track", "dtv1.card//IM_ROBOT.u1", im_group_open_deliver_model={}
        )
    with pytest.raises(ValueError, match="requires an IM_ROBOT or IM_SINGLE"):
        await bot.create_template_card(
            "tpl", "track", "dtv1.card//IM_GROUP.c", im_robot_open_deliver_model={}
        )
    with pytest.raises(ValueError, match="card_template_id"):
        await bot.create_template_card("", "track", "dtv1.card//IM_GROUP.c")
    with pytest.raises(ValueError, match="exceeds"):
        await bot.create_template_card(
            "tpl", "track", "dtv1.card//IM_GROUP.c", card_data={"k": "x" * 300000}
        )
    assert calls == []


@pytest.mark.anyio
async def test_create_template_card_supports_multiple_spaces(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory([json_response(body=DELIVER_OK)])
    await bot.create_template_card(
        "tpl",
        "track",
        "dtv1.card//IM_GROUP.conv;dtv1.card//IM_ROBOT.u1",
        im_group_open_deliver_model={"robotCode": "bot"},
        im_robot_open_deliver_model={"robotCode": "bot"},
    )
    assert calls[0].json["callbackType"] == "STREAM"
    assert calls[0].json["imRobotOpenDeliverModel"] == {"robotCode": "bot"}


@pytest.mark.anyio
async def test_create_template_card_reports_delivery_failures(api_factory) -> None:
    _adapter, bot, _calls, _queue = api_factory(
        [
            json_response(
                body={
                    "success": True,
                    "result": {
                        "outTrackId": "track",
                        "deliverResults": [
                            {"success": True},
                            {"success": False, "errorCode": "space.not.exist"},
                        ],
                    },
                }
            )
        ]
    )
    with pytest.raises(CardDeliveryError) as exc_info:
        await bot.create_template_card("tpl", "track", "dtv1.card//IM_GROUP.c")
    assert exc_info.value.failures == [
        {"success": False, "errorCode": "space.not.exist"}
    ]

    _adapter, bot, _calls, _queue = api_factory([json_response(body={"success": True})])
    with pytest.raises(StreamProtocolError, match="deliverResults"):
        await bot.create_template_card("tpl", "track", "dtv1.card//IM_GROUP.c")


@pytest.mark.anyio
async def test_update_template_card_uses_put(api_factory) -> None:
    _adapter, bot, calls, _queue = api_factory([json_response(body={"success": True})])
    await bot.update_template_card(
        "track",
        {"title": "已更新"},
        out_update_id="u-1",
        user_private_data={"n": 1},
        card_update_options={"updateCardDataByKey": True},
        user_id_type=1,
    )
    assert calls[0].method == "PUT"
    assert calls[0].url.path == "/v1.0/card/instances"
    assert calls[0].json == {
        "outTrackId": "track",
        "cardData": '{"title": "已更新"}',
        "outUpdateId": "u-1",
        "userPrivateData": '{"n": 1}',
        "cardUpdateOptions": '{"updateCardDataByKey": true}',
        "userIdType": 1,
    }

    _adapter, bot, _calls, _queue = api_factory(
        [json_response(body={"success": False})]
    )
    with pytest.raises(StreamProtocolError, match="did not confirm"):
        await bot.update_template_card("track", {"title": "x"})
