"""Template card creation, delivery and updates."""

from typing import TYPE_CHECKING, Any

from nonebot.adapters.dingtalk.exception import CardDeliveryError, DingTalkProtocolError

from ._base import encode_json_param, request_json, require_text, require_text_param

if TYPE_CHECKING:
    from nonebot.adapters.dingtalk.adapter import Adapter
    from nonebot.adapters.dingtalk.bot import Bot

CREATE_PATH = "/v1.0/card/instances/createAndDeliver"
UPDATE_PATH = "/v1.0/card/instances"

OPEN_SPACE_PREFIX = "dtv1.card//"
CARD_DATA_LIMIT = 256 * 1024
_GROUP_SPACE = "IM_GROUP"
_ROBOT_SPACES = frozenset({"IM_ROBOT", "IM_SINGLE"})


def _space_kinds(open_space_id: Any) -> set[str]:
    if not isinstance(open_space_id, str) or not open_space_id.startswith(OPEN_SPACE_PREFIX):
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


def _validate_deliver_models(spaces: set[str], group_model: Any, robot_model: Any) -> None:
    if group_model is not None and _GROUP_SPACE not in spaces:
        raise ValueError("im_group_open_deliver_model requires an IM_GROUP open space.")
    if robot_model is not None and not (spaces & _ROBOT_SPACES):
        raise ValueError("im_robot_open_deliver_model requires an IM_ROBOT or IM_SINGLE open space.")


async def create(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """Create and deliver a template card."""
    open_space_id = data.get("open_space_id")
    spaces = _space_kinds(open_space_id)
    group_model = data.get("im_group_open_deliver_model")
    robot_model = data.get("im_robot_open_deliver_model")
    _validate_deliver_models(spaces, group_model, robot_model)

    body: dict[str, Any] = {
        "cardTemplateId": require_text_param(data.get("card_template_id"), "card_template_id"),
        "outTrackId": require_text_param(data.get("out_track_id"), "out_track_id"),
        "openSpaceId": open_space_id,
        "callbackType": "STREAM",
        "userIdType": int(data.get("user_id_type", 1)),
    }
    if data.get("card_data") is not None:
        body["cardData"] = encode_json_param(data["card_data"], "card_data", CARD_DATA_LIMIT)
    if data.get("private_data") is not None:
        body["privateData"] = encode_json_param(data["private_data"], "private_data", CARD_DATA_LIMIT)
    if group_model is not None:
        body["imGroupOpenDeliverModel"] = group_model
    if robot_model is not None:
        body["imRobotOpenDeliverModel"] = robot_model

    receipt = await request_json(adapter, CREATE_PATH, body, token=await bot.get_access_token())
    result = receipt.get("result")
    deliveries = result.get("deliverResults") if isinstance(result, dict) else None
    if not isinstance(deliveries, list) or not deliveries:
        raise DingTalkProtocolError("DingTalk card delivery receipt has no deliverResults.")
    failures = [item for item in deliveries if not (isinstance(item, dict) and item.get("success") is True)]
    if failures:
        raise CardDeliveryError(failures)
    require_text(result, "outTrackId", "card delivery")
    return receipt


async def update(adapter: "Adapter", bot: "Bot", data: dict[str, Any]) -> Any:
    """Update a template card."""
    body: dict[str, Any] = {
        "outTrackId": require_text_param(data.get("out_track_id"), "out_track_id"),
        "cardData": encode_json_param(data.get("card_data"), "card_data", CARD_DATA_LIMIT),
    }
    if data.get("out_update_id") is not None:
        body["outUpdateId"] = require_text_param(data["out_update_id"], "out_update_id")
    if data.get("user_private_data") is not None:
        body["userPrivateData"] = encode_json_param(data["user_private_data"], "user_private_data", CARD_DATA_LIMIT)
    if data.get("card_update_options") is not None:
        body["cardUpdateOptions"] = encode_json_param(
            data["card_update_options"], "card_update_options", CARD_DATA_LIMIT
        )
    if data.get("user_id_type") is not None:
        body["userIdType"] = int(data["user_id_type"])

    receipt = await request_json(adapter, UPDATE_PATH, body, token=await bot.get_access_token(), method="PUT")
    if receipt.get("success") is not True:
        raise DingTalkProtocolError("DingTalk did not confirm the card update.")
    return receipt
