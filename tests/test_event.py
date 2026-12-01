import json

import pytest

from nonebot.adapters.dingtalk.event import (
    CardCallbackEvent,
    GroupMessageEvent,
    PrivateMessageEvent,
    parse_event,
)
from nonebot.adapters.dingtalk.models.payload import StreamProtocol, StreamTopic


def event(data, topic=StreamTopic.BOT_MESSAGE):
    frame = StreamProtocol.decode(
        json.dumps({"type": "CALLBACK", "headers": {"topic": topic}, "data": data})
    )
    return parse_event(frame, "app")


def test_group_and_private(callbacks):
    group = event(callbacks["group"])
    assert isinstance(group, GroupMessageEvent)
    assert group.sender.display_name == "Lin"
    assert group.sender.is_admin is False
    assert group.conversation.name == "运维群"
    assert group.is_tome()
    assert group.get_session_id() == "group_team_u"
    assert group.self_id == "app"
    private = event(callbacks["private"])
    assert isinstance(private, PrivateMessageEvent)
    assert private.is_tome()
    assert private.get_session_id() == "private_user"
    assert private.get_plaintext() == " Hi "


def test_card(callbacks):
    card = event(callbacks["card"], StreamTopic.CARD_CALLBACK)
    assert isinstance(card, CardCallbackEvent)
    assert card.action_ids == ["go"]
    assert card.params == {"n": 2}
    assert card.action_name is None
    assert card.context == {}
    assert card.conversation.id == "team"
    assert card.get_user_id() == "u"
    with pytest.raises(ValueError, match="no message"):
        card.get_message()


def test_unknown_conversation():
    assert not event({"conversationType": "?"}).is_tome()
    with pytest.raises(ValueError, match="session ID"):
        event({}).get_session_id()


@pytest.mark.parametrize("name", ["demo_authorize", "demo_decline"])
@pytest.mark.parametrize("encoded", [True, False])
def test_a2ui_button_callback(name, encoded):
    envelope = {
        "action": {"name": name, "context": {"action": name}, "sourceComponentId": name}
    }
    content = {"a2uiEvent": json.dumps(envelope) if encoded else envelope}
    card = event({"content": json.dumps(content)}, StreamTopic.CARD_CALLBACK)
    assert card.action_name == name
    assert card.context == {"action": name}
    assert card.content == content


@pytest.mark.parametrize(
    "content",
    [
        {"cardPrivateData": {"actionIds": ["a", "b"], "params": {"n": 1}}},
        {"unrecognized": {"action": "submit_incident"}},
    ],
)
def test_ambiguous_card_action_preserves_content(content):
    card = event({"content": content}, StreamTopic.CARD_CALLBACK)
    assert card.action_name is None
    assert card.content == content
