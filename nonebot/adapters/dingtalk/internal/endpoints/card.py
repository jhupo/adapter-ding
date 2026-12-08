"""新版卡片平台模板卡片接口处理器：创建投放、更新实例。"""

import json
from typing import TYPE_CHECKING, Any

from nonebot.adapters.dingtalk.exception import CardDeliveryError, StreamProtocolError

from ._base import request_json, require_text

if TYPE_CHECKING:
    from nonebot.adapters.dingtalk.adapter import Adapter
    from nonebot.adapters.dingtalk.bot import Bot

CREATE_PATH = "/v1.0/card/instances/createAndDeliver"
UPDATE_PATH = "/v1.0/card/instances"

OPEN_SPACE_PREFIX = "dtv1.card//"
CARD_DATA_LIMIT = 256 * 1024
_GROUP_SPACE = "IM_GROUP"
_ROBOT_SPACES = frozenset({"IM_ROBOT", "IM_SINGLE"})


def _require_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string.")
    return value


def _encode_json(value: Any, label: str) -> str:
    if isinstance(value, str):
        encoded = value
    elif isinstance(value, dict):
        encoded = json.dumps(value, ensure_ascii=False)
    else:
        raise ValueError(f"{label} must be a dict or a JSON string.")
    if len(encoded.encode("utf-8")) > CARD_DATA_LIMIT:
        raise ValueError(f"{label} exceeds {CARD_DATA_LIMIT} bytes.")
    return encoded


def _space_kinds(open_space_id: Any) -> set[str]:
    if not isinstance(open_space_id, str) or not open_space_id.startswith(
        OPEN_SPACE_PREFIX
    ):
        raise ValueError(f"open_space_id must start with {OPEN_SPACE_PREFIX!r}.")
    kinds: set[str] = set()
    for part in open_space_id.split(";"):
        space = part.strip()
        if space.startswith(OPEN_SPACE_PREFIX):
            space = space.removeprefix(OPEN_SPACE_PREFIX)
        kind, sep, identifier = space.partition(".")
        if not sep or not identifier.strip():
            raise ValueError(f"Invalid open_space_id space: {part!r}")
        kinds.add(kind.upper())
    if not kinds:
        raise ValueError("open_space_id must contain at least one space.")
    return kinds


def _validate_deliver_models(
    spaces: set[str], group_model: Any, robot_model: Any
) -> None:
    if group_model is not None and _GROUP_SPACE not in spaces:
        raise ValueError(
            "im_group_open_deliver_model requires an IM_GROUP open space."
        )
    if robot_model is not None and not (spaces & _ROBOT_SPACES):
        raise ValueError(
            "im_robot_open_deliver_model requires an IM_ROBOT or IM_SINGLE open space."
        )


async def create(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """创建并投放模板卡片实例。"""
    open_space_id = data.get("open_space_id")
    spaces = _space_kinds(open_space_id)
    group_model = data.get("im_group_open_deliver_model")
    robot_model = data.get("im_robot_open_deliver_model")
    _validate_deliver_models(spaces, group_model, robot_model)

    body: dict[str, Any] = {
        "cardTemplateId": _require_text(
            data.get("card_template_id"), "card_template_id"
        ),
        "outTrackId": _require_text(data.get("out_track_id"), "out_track_id"),
        "openSpaceId": open_space_id,
        # 回调只走 Stream，无需注册公网回调地址。
        "callbackType": "STREAM",
        "userIdType": int(data.get("user_id_type", 1)),
    }
    if data.get("card_data") is not None:
        body["cardData"] = _encode_json(data["card_data"], "card_data")
    if data.get("private_data") is not None:
        body["privateData"] = _encode_json(data["private_data"], "private_data")
    if group_model is not None:
        body["imGroupOpenDeliverModel"] = group_model
    if robot_model is not None:
        body["imRobotOpenDeliverModel"] = robot_model

    receipt = await request_json(
        adapter, CREATE_PATH, body, token=await bot.access_token()
    )
    result = receipt.get("result")
    deliveries = result.get("deliverResults") if isinstance(result, dict) else None
    if not isinstance(deliveries, list) or not deliveries:
        raise StreamProtocolError(
            "DingTalk card delivery receipt has no deliverResults."
        )
    failures = [
        item
        for item in deliveries
        if not (isinstance(item, dict) and item.get("success") is True)
    ]
    if failures:
        raise CardDeliveryError(failures)
    require_text(result, "outTrackId", "card delivery")
    return receipt


async def update(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """更新模板卡片实例。"""
    body: dict[str, Any] = {
        "outTrackId": _require_text(data.get("out_track_id"), "out_track_id"),
        "cardData": _encode_json(data.get("card_data"), "card_data"),
    }
    if data.get("out_update_id") is not None:
        body["outUpdateId"] = _require_text(data["out_update_id"], "out_update_id")
    if data.get("user_private_data") is not None:
        body["userPrivateData"] = _encode_json(
            data["user_private_data"], "user_private_data"
        )
    if data.get("card_update_options") is not None:
        body["cardUpdateOptions"] = _encode_json(
            data["card_update_options"], "card_update_options"
        )
    if data.get("user_id_type") is not None:
        body["userIdType"] = int(data["user_id_type"])

    receipt = await request_json(
        adapter, UPDATE_PATH, body, token=await bot.access_token(), method="PUT"
    )
    if receipt.get("success") is not True:
        raise StreamProtocolError("DingTalk did not confirm the card update.")
    return receipt
