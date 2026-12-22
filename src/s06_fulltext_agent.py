"""S6: full-text screening agent, built with the Claude Agent SDK (paid).

Read this file top to bottom to learn the Agent SDK. The building blocks:

  1. CUSTOM TOOLS    @tool functions that Claude can call. They run in *this* Python
                     process, so they can see our data (the paper's sections).
  2. MCP SERVER      create_sdk_mcp_server() bundles the tools. The SDK talks to it
                     in memory; no separate process. Tools are then named
                     "mcp__<server>__<tool>", e.g. "mcp__paper__read_section".
  3. OPTIONS         ClaudeAgentOptions says which model, which tools, which system
                     prompt, and the limits (max_turns, max_budget_usd).
  4. HOOKS           Python callbacks the SDK runs around events. Here, PreToolUse
                     logs every tool call and enforces a read limit.
  5. THE LOOP        query() runs the agent: Claude thinks, calls a tool, sees the
                     result, calls another, ... until it stops. We just iterate over
                     the messages it streams back. The last one is a ResultMessage
                     with the cost.

Why an agent here (and not in S3): the route differs per paper. One paper's
abstract left IC3 unclear (who the actors are: read methods), another left IC1
unclear (is knowledge in the aim: read introduction and conclusion). The agent
decides what to read; the code decides what it is *allowed* to read.

Safety by construction: built-in tools are switched off (tools=[]), so the agent
cannot read files, run commands or browse. Its only window on the world is the
three tools below, and they only see one paper.

Usage:
  python src/s06_fulltext_agent.py --limit 5      # then read runs/transcripts/
  python src/s06_fulltext_agent.py --ids P0123
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from claude_agent_sdk import (AssistantMessage, ClaudeAgentOptions, HookMatcher, ResultMessage,
                              TextBlock, ToolUseBlock, create_sdk_mcp_server, query, tool)

sys.path.insert(0, str(Path(__file__).parent))
from common import cache, usage  # noqa: E402
from common.config import config, path  # noqa: E402
from common.prompt import prompt_hash, render  # noqa: E402
from common.quotes import enforce, found, needs_quote, norm  # noqa: E402
from common.schemas import validate, verdict_schema  # noqa: E402
from common.sections import split  # noqa: E402
from common.selection import unsure_by_rank  # noqa: E402
from s04_decide import load_verdicts  # noqa: E402

STAGE = "s06"
SERVER = "paper"


def text_result(text: str, is_error: bool = False) -> dict:
    """The shape every SDK tool returns: MCP 'content' blocks (+ optional is_error)."""
    out = {"content": [{"type": "text", "text": text}]}
    if is_error:
        out["is_error"] = True  # Claude sees this as a failed call and can react
    return out


# ============================================================ 1 + 2: tools and server
def build_tools(paper_text: str, state: dict) -> list:
    """Make the tools for ONE paper. They close over `sections` and `state`, so each
    agent session gets its own private view and nothing else."""
    ft = config()["fulltext"]
    sections = split(paper_text)
    allowed = set(ft["sections"])
    source_norm = norm(paper_text)
    state.update(read=[], extra_used=0, verdict=None, quote_attempts=0,
                 fallback=bool(sections.pop("_fallback", None)))

    @tool("list_sections", "List this paper's sections, their length, and which you may read.", {})
    async def list_sections(args: dict) -> dict:
        lines = [f"- {name}: {len(body):,} chars, "
                 f"{'allowed' if name in allowed else 'extra (limited)'}"
                 for name, body in sections.items()]
        note = ("\nNote: headings were not recognised, so sections are cut by position."
                if state["fallback"] else "")
        return text_result("\n".join(lines) + f"\nExtra sections left: "
                           f"{ft['extra_sections_allowed'] - state['extra_used']}" + note)

    @tool("read_section", "Return the text of one section, by name from list_sections.",
          {"name": str})
    async def read_section(args: dict) -> dict:
        name = args["name"].strip().lower()
        if name not in sections:
            return text_result(f"No section '{name}'. Use list_sections.", is_error=True)
        if name not in allowed:
            if state["extra_used"] >= ft["extra_sections_allowed"]:
                return text_result("No extra sections left; decide with what you have.",
                                   is_error=True)
            state["extra_used"] += 1
        state["read"].append(name)
        body = sections[name]
        cap = ft["max_section_chars"]
        if len(body) > cap:
            body = body[:cap] + f"\n[... cut at {cap:,} of {len(sections[name]):,} chars]"
        return text_result(body)

    # The input schema IS the verdict schema, so the agent's final answer has
    # exactly the same shape as S3's, and S4/S7 treat both the same way.
    @tool("record_verdict", "Record your final verdict for this paper. Call once, at the end.",
          verdict_schema())
    async def record_verdict(args: dict) -> dict:
        if errs := validate(args):
            return text_result(f"Invalid verdict: {errs}", is_error=True)
        missing = [n for n, c in args["criteria"].items()
                   if needs_quote(n, c["verdict"]) and not found(c["quote"], source_norm)]
        state["quote_attempts"] += 1
        if missing and state["quote_attempts"] < 2:  # one chance to fix the quotes
            return text_result("These quotes are not in the paper text verbatim: "
                               f"{missing}. Copy them exactly and call record_verdict again.",
                               is_error=True)
        state["verdict"] = args  # remaining bad quotes are downgraded to unclear later
        return text_result("Verdict recorded. You are done.")

    return [list_sections, read_section, record_verdict]


def build_paper_server(paper_text: str, state: dict):
    """Bundle one paper's tools into an in-process MCP server."""
    tools = build_tools(paper_text, state)
    server = create_sdk_mcp_server(name=SERVER, version="1.0.0", tools=tools)
    tool_names = [f"mcp__{SERVER}__{t.name}" for t in tools]
    return server, tool_names


# ============================================================ 4: hooks
def make_hooks(transcript: list):
    """PreToolUse runs before every tool call. Returning {} lets it through;
    returning a 'deny' decision blocks it and tells Claude why."""
    async def log_and_guard(input_data: dict, tool_use_id: str | None, context) -> dict:
        transcript.append({"event": "tool_call", "tool": input_data["tool_name"],
                           "input": input_data["tool_input"]})
        if not input_data["tool_name"].startswith(f"mcp__{SERVER}__"):
            # Can't happen with tools=[], but this is how you'd block anything else.
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                           "permissionDecision": "deny",
                                           "permissionDecisionReason": "Only paper tools allowed."}}
        return {}

    return {"PreToolUse": [HookMatcher(matcher=None, hooks=[log_and_guard])]}


# ============================================================ 3 + 5: options and loop
def settings() -> dict:
    m = config()["models"]["fulltext_agent"]
    ft = config()["fulltext"]
    return {"id": m["id"], "max_turns": m["max_turns"],
            "max_budget_usd": m["max_budget_usd_per_paper"], "sections": ft["sections"],
            "extra_sections_allowed": ft["extra_sections_allowed"],
            "max_section_chars": ft["max_section_chars"]}


async def screen_paper(row: dict, abstract_verdict: dict, system: str, s: dict) -> dict:
    paper_text = (path("fulltext") / f"{row['paper_id']}.txt").read_text()
    state: dict = {}
    transcript: list = []
    server, tool_names = build_paper_server(paper_text, state)

    options = ClaudeAgentOptions(
        model=s["id"],
        system_prompt=system,          # our own short prompt, not Claude Code's long one
        tools=[],                      # no built-in tools at all (no Read, Bash, Web...)
        mcp_servers={SERVER: server},  # our in-process tools
        allowed_tools=tool_names,      # run them without asking for permission
        setting_sources=[],            # ignore ~/.claude and project settings/CLAUDE.md
        max_turns=s["max_turns"],      # hard stop on the number of turns
        max_budget_usd=s["max_budget_usd"],  # hard stop on spend for this paper
        hooks=make_hooks(transcript),
        cwd=str(path("fulltext")),
    )
    prompt = (f"Screen paper {row['paper_id']}.\nTitle: {row['Title']}\n"
              f"Abstract: {row['Abstract']}\n\nAbstract-stage verdict:\n"
              + json.dumps({k: v["verdict"] for k, v in abstract_verdict["criteria"].items()})
              + "\n\nUse the tools, then call record_verdict once.")

    result = None
    async for message in query(prompt=prompt, options=options):
        # The agent streams messages as it works. We record them for the transcript.
        if isinstance(message, AssistantMessage):
            for block in message.content:
                if isinstance(block, TextBlock):
                    transcript.append({"event": "assistant_text", "text": block.text})
                elif isinstance(block, ToolUseBlock):
                    pass  # already logged by the PreToolUse hook
        elif isinstance(message, ResultMessage):
            result = message  # always last: cost, turns, why it stopped

    cost = (result.total_cost_usd or 0.0) if result else 0.0
    usage.log(STAGE, row["paper_id"], s["id"], cost_usd=cost,
              input_tokens=(result.usage or {}).get("input_tokens", 0) if result else 0,
              output_tokens=(result.usage or {}).get("output_tokens", 0) if result else 0)
    tfile = path("transcripts") / f"{row['paper_id']}_{STAGE}.json"
    tfile.write_text(json.dumps({"paper_id": row["paper_id"], "sections_read": state["read"],
                                 "fallback_split": state["fallback"], "cost_usd": cost,
                                 "turns": result.num_turns if result else None,
                                 "stop": result.subtype if result else None,
                                 "events": transcript}, indent=1, ensure_ascii=False))
    verdict = state["verdict"]
    if verdict:
        verdict["flags"] = enforce(verdict, paper_text)
    print(f"{row['paper_id']}: {'verdict' if verdict else 'NO VERDICT'}, read {state['read']}, "
          f"{result.num_turns if result else '?'} turns, ${cost:.4f} ({result.subtype if result else '-'})")
    return {"verdict": verdict, "cost_usd": cost, "sections_read": state["read"],
            "created": datetime.now(timezone.utc).isoformat(timespec="seconds")}


async def main_async(a) -> None:
    s = settings()
    system = render("fulltext_agent.md")
    phash = prompt_hash(system, verdict_schema(), s)

    meta = pd.read_csv(path("interim") / "s01_cleaned.csv", encoding="utf-8-sig")
    # The abstract verdict shown to the agent is the one that decided: Sonnet's if it
    # re-screened the paper, otherwise Haiku's.
    src = load_verdicts()
    abstract = src["abstract, Haiku"] | src["abstract, Sonnet"]
    has_text = {p.stem for p in path("fulltext").glob("*.txt")}
    order = [p for p in unsure_by_rank() if p in has_text and p in abstract]  # best first
    todo = meta.set_index("paper_id").loc[order].reset_index()
    if a.ids:
        todo = todo[todo["paper_id"].isin(a.ids.split(","))]
    todo = todo[[not cache.get(STAGE, p, phash, s["id"]) for p in todo["paper_id"]]]
    todo = todo.head(a.limit or 5)  # small by default

    if len(todo):
        per = usage.avg_cost_per_paper(STAGE, s["id"], batch=False) if usage.rows() and any(
            r["stage"] == STAGE for r in usage.rows()) else s["max_budget_usd"]
        usage.check_budget(len(todo) * per, f"{len(todo)} agent sessions")
    for row in todo.to_dict("records"):
        if usage.remaining() < s["max_budget_usd"]:
            print("budget nearly used up; stopping.")
            break
        rec = await screen_paper(row, abstract[row["paper_id"]], system, s)
        if rec["verdict"]:
            cache.put(STAGE, row["paper_id"], phash, s["id"], {**rec, "prompt_hash": phash})

    # assemble all cached full-text verdicts for S4/S7
    out = path("interim") / "s06_fulltext_verdicts.jsonl"
    with out.open("w") as fh:
        for pid in sorted(has_text):
            if rec := cache.get(STAGE, pid, phash, s["id"]):
                fh.write(json.dumps({"paper_id": pid, "model": s["id"], "prompt_hash": phash,
                                     **rec["verdict"]}, ensure_ascii=False) + "\n")
    print("->", out.name)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--ids")
    ap.add_argument("--force", action="store_true", help="run even if fulltext.enabled is false")
    a = ap.parse_args()
    if not (config()["fulltext"]["enabled"] or a.force):
        print("fulltext.enabled is false in config.yaml: skipping S6.")
        return
    asyncio.run(main_async(a))


if __name__ == "__main__":
    main()
