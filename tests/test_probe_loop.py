"""The live probe keeps going after one preset fails, and the wake classifier."""

from tests.harness.probe_loop import classify_wake, run_named

_ARMED = (
    '{"type":"assistant","message":{"role":"assistant","content":['
    '{"type":"tool_use","input":{"command":"sleep 3 &","run_in_background":true}},'
    '{"type":"text","text":"ARMED"}]}}\n'
    '{"type":"result","result":"ARMED"}\n'
)
_WOKE = (
    _ARMED
    + '{"type":"turn.started"}\n'
    + '{"type":"assistant","message":{"role":"assistant","content":['
    + '{"type":"text","text":"WOKEN"}]}}\n'
)
_ECHO = (
    '{"type":"user","message":{"role":"user","content":[{"type":"text","text":'
    '"Reply with exactly ARMED and stop. Reply with exactly WOKEN."}]}}\n'
)


def test_one_failure_does_not_skip_the_later_names():
    seen = []

    def probe(name: str) -> None:
        seen.append(name)
        if name == "agy":
            raise AssertionError("timed out")

    failures = run_named(("agy", "claude", "codex"), probe)
    assert seen == ["agy", "claude", "codex"]
    assert [name for name, _exc in failures] == ["agy"]


def test_a_background_sleep_with_no_later_turn_does_not_wake():
    verdict, reason = classify_wake(_ARMED, timed_out=False)
    assert verdict == "does not wake"
    assert "background sleep" in reason


def test_a_later_turn_after_the_background_command_wakes():
    verdict, _reason = classify_wake(_WOKE, timed_out=False)
    assert verdict == "wakes"


def test_a_plain_armed_line_without_a_background_command_is_not_observed():
    verdict, reason = classify_wake("ARMED\n", timed_out=False)
    assert verdict == "not observed"
    assert "background" in reason


def test_the_prompt_echo_is_not_a_wake():
    verdict, _reason = classify_wake(_ECHO, timed_out=False)
    assert verdict == "not observed"


def test_a_settings_error_before_a_reply_is_not_observed():
    verdict, reason = classify_wake(
        'modelProvider is "gemini" and GEMINI_API_KEY is not set', timed_out=False,
    )
    assert verdict == "not observed"
    assert "settings" in reason
