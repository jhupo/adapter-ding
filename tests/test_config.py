"""Tests for Config, BotConfig, DedupeRing, and driver checks."""

import json

from nonebot.config import Config as NoneBotConfig
from nonebot.config import Env
from nonebot.drivers.none import Driver as NoneDriver
import pytest

import nonebot
from nonebot.adapters.dingtalk import Adapter
from nonebot.adapters.dingtalk.config import Config
from nonebot.adapters.dingtalk.utils import DedupeRing


def test_credentials_from_project_or_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bots = [
        {"DINGTALK_CLIENT_ID": "a", "DINGTALK_SECRET": "secret-a"},
        {"DINGTALK_CLIENT_ID": "b", "DINGTALK_SECRET": "secret-b"},
    ]

    def read_bots(**values):
        driver = NoneDriver(Env(), NoneBotConfig(_env_file=None, **values))
        monkeypatch.setattr(nonebot, "_driver", driver)
        return nonebot.get_plugin_config(Config).dingtalk_bots

    monkeypatch.delenv("DINGTALK_BOTS", raising=False)
    assert read_bots() == []
    monkeypatch.setenv("DINGTALK_BOTS", json.dumps(bots))
    credentials = read_bots()
    assert [b.client_id for b in credentials] == ["a", "b"]
    assert "secret-a" not in repr(credentials)
    assert read_bots(dingtalk_bots=bots[1:]) == credentials[1:]
    assert read_bots(dingtalk_bots=[]) == []


def test_dedupe_ring_capacity_and_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 100.0
    monkeypatch.setattr("nonebot.adapters.dingtalk.utils.time.monotonic", lambda: now)

    ring = DedupeRing(capacity=2, ttl=10.0)
    assert ring.seen_or_record("m1") is False
    assert ring.seen_or_record("m1") is True
    assert ring.seen_or_record("m2") is False
    assert ring.seen_or_record("m3") is False  # evicts the first recorded key
    assert ring.seen_or_record("m1") is False

    now += 15.0  # expire all
    assert len(ring) == 0
    assert ring.seen_or_record("m2") is False


def test_duplicate_does_not_extend_expiry(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 0
    monkeypatch.setattr("nonebot.adapters.dingtalk.utils.time.monotonic", lambda: now)
    ring = DedupeRing(ttl=10)
    assert not ring.seen_or_record("A")
    now = 5
    assert not ring.seen_or_record("B")
    now = 6
    assert ring.seen_or_record("A")
    now = 10
    assert len(ring) == 1
    assert not ring.seen_or_record("A")
    assert ring.seen_or_record("B")


def test_adapter_requires_http_and_ws_mixins() -> None:
    driver = NoneDriver(Env(), NoneBotConfig())
    with pytest.raises(TypeError, match="HTTPClientMixin and WebSocketClientMixin"):
        Adapter(driver)
