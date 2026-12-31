# Trace formats

`assumptionledger extract` reads two shapes. Both may be JSON or YAML; the file is sniffed, not
guessed from the extension.

## Native

The one to emit if you control the producer. A trace is a list of steps; a step is a tool
name plus its arguments.

```json
{
  "trace_version": "0.1",
  "agent": "hotfix-bot",
  "steps": [
    { "tool": "read_file", "arguments": { "path": "deploy/notes.md" } },
    { "tool": "bash", "arguments": { "command": "git checkout main" } },
    { "tool": "write_file", "arguments": { "path": "src/app.py", "content": "..." } },
    { "tool": "bash", "arguments": { "command": "git push origin main", "cwd": "/srv/app" } }
  ]
}
```

| Field | Required | Notes |
|---|---|---|
| `steps` | yes | A list. An empty list is valid and produces an empty ledger. |
| `steps[].tool` | yes | Also accepted as `name`. Matched case-insensitively, and a namespaced name like `mcp.fs.edit_file` matches a rule for `edit_file`. |
| `steps[].arguments` | no | Also accepted as `args` or `input`. Non-string values are stringified for matching; nested objects are skipped. |
| `steps[].index` | no | Defaults to position. Recorded on each assumption's `origin`. |
| `agent` | no | Carried through for provenance. |
| `trace_version` | no | Currently unused; include it anyway. |

You do not need the whole run. A trace of the *next* step is exactly as useful as a trace
of the last hundred, and is the intended use before an action: every step is checked against
now, not against what the steps before it will do.

## OpenAI messages

A `messages` array, or a bare list of messages. Only `tool_calls` (and the legacy
`function_call`) become steps; ordinary content is ignored.

```json
{
  "messages": [
    { "role": "user", "content": "ship the hotfix" },
    {
      "role": "assistant",
      "tool_calls": [
        {
          "id": "call_1",
          "type": "function",
          "function": { "name": "bash", "arguments": "{\"command\": \"git push origin main\"}" }
        }
      ]
    }
  ]
}
```

`function.arguments` is the JSON string OpenAI sends. If it does not parse, the raw text is
kept under `_raw` rather than dropped, so a rule with no `argument` filter can still match
it.

## Adding another format

`good-first-issue`. Write a loader in `src/assumptionledger/extract/traces.py` that
produces `Step` objects and add it to the sniffing in `load_trace_data`. LangGraph, CrewAI
and Claude Code transcripts are all open. The rules never see the original file, so a new
loader immediately gets all 30 of them.
