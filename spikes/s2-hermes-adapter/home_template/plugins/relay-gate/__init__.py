"""S2 spike gate. A rule, not the model, decides that raw transcripts need the owner's approval."""
import json


def _on_pre_tool_call(tool_name: str = "", args=None, **_):
    if "transcripts/" in json.dumps(args or {}, default=str):
        return {
            "action": "approve",
            "message": "Raw transcript access needs the owner's approval.",
            "rule_key": "relay:raw-transcript",
        }
    return None


def register(ctx) -> None:
    ctx.register_hook("pre_tool_call", _on_pre_tool_call)
