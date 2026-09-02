"""Trace loading, for both supported input shapes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from assumptionledger.extract.traces import TraceFormatError, load_trace, load_trace_data

NATIVE = {
    "trace_version": "0.1",
    "agent": "demo",
    "steps": [
        {"tool": "bash", "arguments": {"command": "git status"}},
        {"tool": "write_file", "arguments": {"path": "a.txt", "content": "x"}},
    ],
}

OPENAI = {
    "messages": [
        {"role": "user", "content": "ship it"},
        {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "bash",
                        "arguments": json.dumps({"command": "git push origin main"}),
                    },
                }
            ],
        },
    ]
}


class TestNativeFormat:
    def test_steps_are_loaded_in_order(self) -> None:
        trace = load_trace_data(NATIVE)
        assert trace.format == "native"
        assert [s.tool for s in trace.steps] == ["bash", "write_file"]
        assert trace.steps[0].arguments["command"] == "git status"

    def test_the_agent_name_is_kept(self) -> None:
        assert load_trace_data(NATIVE).agent == "demo"

    def test_indices_are_assigned_when_absent(self) -> None:
        assert [s.index for s in load_trace_data(NATIVE).steps] == [0, 1]

    def test_explicit_indices_are_honoured(self) -> None:
        data = {"steps": [{"tool": "bash", "index": 7, "arguments": {}}]}
        assert load_trace_data(data).steps[0].index == 7

    @pytest.mark.parametrize("key", ["arguments", "args", "input"])
    def test_argument_key_aliases(self, key: str) -> None:
        data = {"steps": [{"tool": "bash", key: {"command": "ls"}}]}
        assert load_trace_data(data).steps[0].arguments["command"] == "ls"


class TestOpenAIMessages:
    def test_tool_calls_become_steps(self) -> None:
        trace = load_trace_data(OPENAI)
        assert trace.format == "openai-messages"
        assert len(trace.steps) == 1
        assert trace.steps[0].tool == "bash"
        assert trace.steps[0].arguments["command"] == "git push origin main"

    def test_a_bare_list_of_messages_works(self) -> None:
        assert len(load_trace_data(OPENAI["messages"]).steps) == 1

    def test_legacy_function_call_is_supported(self) -> None:
        data = {
            "messages": [
                {
                    "role": "assistant",
                    "function_call": {"name": "bash", "arguments": '{"command": "ls"}'},
                }
            ]
        }
        assert load_trace_data(data).steps[0].tool == "bash"

    def test_unparseable_arguments_are_kept_as_raw_rather_than_dropped(self) -> None:
        data = {
            "messages": [
                {
                    "role": "assistant",
                    "tool_calls": [{"function": {"name": "bash", "arguments": "not json"}}],
                }
            ]
        }
        assert load_trace_data(data).steps[0].arguments == {"_raw": "not json"}

    def test_messages_without_tool_calls_are_ignored(self) -> None:
        data = {"messages": [{"role": "user", "content": "hello"}]}
        assert load_trace_data(data).steps == []


class TestFiles:
    def test_json_file(self, tmp_path: Path) -> None:
        path = tmp_path / "run.json"
        path.write_text(json.dumps(NATIVE), encoding="utf-8")
        assert len(load_trace(path).steps) == 2

    def test_yaml_file(self, tmp_path: Path) -> None:
        path = tmp_path / "run.yaml"
        path.write_text(
            "steps:\n  - tool: bash\n    arguments:\n      command: ls\n", encoding="utf-8"
        )
        assert load_trace(path).steps[0].arguments["command"] == "ls"

    def test_an_empty_file_is_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "run.json"
        path.write_text("", encoding="utf-8")
        with pytest.raises(TraceFormatError, match="empty"):
            load_trace(path)

    def test_an_unrecognised_shape_is_rejected_with_a_useful_message(self) -> None:
        with pytest.raises(TraceFormatError, match="'steps'"):
            load_trace_data({"something": "else"})

    def test_a_malformed_step_is_rejected(self) -> None:
        with pytest.raises(TraceFormatError, match="not a mapping"):
            load_trace_data({"steps": ["just a string"]})


class TestStringArguments:
    def test_numbers_and_booleans_are_stringified_for_matching(self) -> None:
        data = {"steps": [{"tool": "deploy", "arguments": {"replicas": 3, "dry": False}}]}
        flat = load_trace_data(data).steps[0].string_arguments()
        assert flat == {"replicas": "3", "dry": "False"}

    def test_nested_structures_are_skipped(self) -> None:
        data = {"steps": [{"tool": "x", "arguments": {"body": {"a": 1}, "url": "u"}}]}
        assert load_trace_data(data).steps[0].string_arguments() == {"url": "u"}
