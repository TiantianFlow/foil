"""The Playwright channel is opt-in and does not launch a browser."""

from __future__ import annotations

import pytest

from tests.playwright_launch import chromium_launch_options


def test_an_unset_channel_adds_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FOIL_PLAYWRIGHT_CHANNEL", raising=False)
    assert chromium_launch_options() == {}


def test_an_empty_channel_adds_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FOIL_PLAYWRIGHT_CHANNEL", "  ")
    assert chromium_launch_options() == {}


def test_a_set_channel_is_the_only_launch_option(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FOIL_PLAYWRIGHT_CHANNEL", "chrome")
    assert chromium_launch_options() == {"channel": "chrome"}
