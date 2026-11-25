"""Provider-agnostic LLM client with caching, cost tracking and a hard budget.

Providers:
  * openai    : api.openai.com (Chat Completions)
  * gemini    : Google's OpenAI-compatible endpoint
  * anthropic : Claude through the Anthropic SDK (Messages API); messages are written in the
                Chat Completions format everywhere else and converted here
  * local     : reloadable vLLM endpoints, optionally reached through SSH tunnels (local.py)
  * mock      : deterministic in-process stub for offline tests

Every call is cached on disk (SQLite) keyed by (provider, model, messages, params),
so re-running an experiment never pays twice.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from .config import load_secrets, model_for
from .prompts import prompt_of

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/openai/"
JSON_ONLY = "Reply with a single JSON object only, without code fences or commentary."
# Errors that retrying cannot fix (account, key or permission problems).
MAX_OUTPUT_TOKENS = 65536   # the most a cut-off reply is retried with
FATAL_ERRORS = ("insufficient_quota", "credit_balance", "credit balance", "invalid_api_key",
                "PERMISSION_DENIED", "authentication_error", "permission_error")


BUDGET_STOP = 3   # exit code of a job stopped by a limit of budget: (the web interface offers to raise it and resume)


def money(v: float) -> str:
    """US dollars as a limit reads: cents, or the exact amount below ten cents ($0.005)."""
    return f"${v:.2f}" if v >= 0.1 or round(v, 2) == v else f"${v:.4f}".rstrip("0")


class BudgetExceeded(RuntimeError):
    """A limit of `budget:` is reached: the total (`stage` None) or one stage's. The job stops cleanly; what it finished
    is saved, and run again after the limit is raised it continues."""

    def __init__(self, msg: str, stage: str | None = None, limit: float = 0.0, spent: float = 0.0):
        super().__init__(msg)
        self.stage, self.limit, self.spent = stage, limit, spent

    def record(self) -> dict:
        return {"ts": time.time(), "stage": self.stage, "limit": self.limit, "spent": round(self.spent, 4), "message": str(self)}


class Refused(RuntimeError):
    """The model declined the request. Not retried; the tokens are still paid for and recorded."""

    def __init__(self, msg: str, pin: int = 0, pout: int = 0):
        super().__init__(msg)
        self.pin, self.pout = pin, pout


class Truncated(RuntimeError):
    """The reply stopped at max_tokens (thinking counts for reasoning models). Retried with a larger limit."""

    def __init__(self, msg: str, pin: int = 0, pout: int = 0):
        super().__init__(msg)
        self.pin, self.pout = pin, pout


class UnusableReply(RuntimeError):
    """The model answered, but no attempt gave a usable reply for this item (not valid JSON, or too long to fit).
    A bulk stage skips the item and carries on (context.Ctx.map); running the stage again retries it."""


class QuotaExhausted(RuntimeError):
    """The provider's daily quota for a model is used up: stop now (retrying cannot help today)."""


BATCH_DISCOUNT = 0.5    # batches (anthropic, openai, gemini): half the price of every token


class CostTracker:
    """Shared by every model of a run. Logs every call to usage.jsonl (with its stage and role) and enforces the budget."""

    def __init__(self, budget: dict | float | None, log_path: str | Path | None = None):
        """`budget`: config.budget_limits() ({total_usd, stages: {stage: limit or None}}), or one total."""
        if not isinstance(budget, dict):
            budget = {"total_usd": float("inf") if budget is None else float(budget), "stages": {}}
        self.budget = budget["total_usd"]
        self.stage_limits: dict[str, float | None] = dict(budget.get("stages") or {})
        self.by_stage: dict[str, float] = {}     # spent per stage (rows of usage.jsonl with their stage)
        self.spent = 0.0
        self.spent_equiv = 0.0   # what calls would have cost without the cache (for fair per-task costs)
        self.calls = 0
        self.cached_calls = 0
        self.lock = threading.Lock()
        self.log_path = Path(log_path) if log_path else None
        self.by_tag: dict[str, dict[str, float]] = {}
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            # the budget is cumulative per run directory (survives restarts)
            if self.log_path.exists():
                for line in self.log_path.read_text().splitlines():
                    try:
                        row = json.loads(line)
                        usd = float(row.get("usd", 0) or 0)
                    except (ValueError, AttributeError):
                        continue
                    self.spent += usd
                    if row.get("stage"):
                        self.by_stage[row["stage"]] = self.by_stage.get(row["stage"], 0.0) + usd
        self.spent_at_start = self.spent

    def room(self, stage: str | None = None) -> float:
        """What can still be spent by a call of this stage: the smaller of the total's and the stage's room."""
        with self.lock:
            r = self.budget - self.spent
            lim = self.stage_limits.get(stage) if stage else None
            if lim is not None:
                r = min(r, lim - self.by_stage.get(stage, 0.0))
            return max(0.0, r)

    def check(self, stage: str | None = None):
        """Before every paid call: both the total and the call's stage must have room. Reaching a limit stops the job
        (budget_stop.json next to usage.jsonl says which limit, for the interface's Resume)."""
        with self.lock:   # read under the same lock add() writes under: parallel workers see the latest total
            e = None
            lim = self.stage_limits.get(stage) if stage else None
            if self.spent >= self.budget:
                e = BudgetExceeded(f"The total budget of {money(self.budget)} is used up (spent ${self.spent:.4f}).",
                                   None, self.budget, self.spent)
            elif lim is not None and self.by_stage.get(stage, 0.0) >= lim:
                from .stagespec import label
                e = BudgetExceeded(f"{label(stage)} reached its limit of {money(lim)} (spent ${self.by_stage.get(stage, 0.0):.4f}).",
                                   stage, lim, self.by_stage.get(stage, 0.0))
            if e is None:
                return
            self._stop(e)

    def hold(self, stage: str | None, waiting: int):
        """A batch the budget had room for only in part: the rest is not asked live at full price; the job stops as
        at a limit, and run again after the limit is raised the requests that waited go in the next batch."""
        from .stagespec import label
        with self.lock:
            lim = self.stage_limits.get(stage) if stage else None
            spent = self.by_stage.get(stage, 0.0) if lim is not None else self.spent
            where = f"{label(stage)} has room left under its limit of {money(lim)}" if lim is not None and \
                lim - spent <= self.budget - self.spent else f"the total budget of {money(self.budget)} has room left"
            self._stop(BudgetExceeded(f"{waiting} batch request(s) wait: {where} for only part of the batch "
                                      f"(spent ${spent:.4f}).", stage if lim is not None else None,
                                      lim if lim is not None else self.budget, spent))

    def _stop(self, e: "BudgetExceeded"):
        if self.log_path:
            self.log_path.with_name("budget_stop.json").write_text(json.dumps(e.record()))
        raise e

    def add(self, stage: str | None, role: str, model: str, tag: str, pin: int, pout: int, cost: float,
            seconds: float, cached: bool, *, endpoint: str | None = None, provider: str | None = None, batch: bool = False,
            prompt: str = ""):
        with self.lock:
            self.spent_equiv += cost
            if cached:
                self.cached_calls += 1
            else:
                self.calls += 1
                self.spent += cost
                if stage:
                    self.by_stage[stage] = self.by_stage.get(stage, 0.0) + cost
            t = self.by_tag.setdefault(tag or "untagged", {"calls": 0, "in": 0, "out": 0, "usd": 0.0, "sec": 0.0})
            t["calls"] += 1
            t["in"] += pin
            t["out"] += pout
            t["usd"] += 0.0 if cached else cost
            t["usd_equiv"] = t.get("usd_equiv", 0.0) + cost
            t["sec"] += seconds
            if self.log_path:
                with open(self.log_path, "a") as f:
                    f.write(json.dumps({"ts": time.time(), "stage": stage, "role": role, "model": model, "tag": tag,
                                        "prompt_tokens": pin, "completion_tokens": pout,
                                        "usd": 0.0 if cached else round(cost, 6),
                                        "seconds": round(seconds, 2), "cached": cached,
                                        "endpoint": endpoint, "provider": provider, **({"prompt": prompt} if prompt else {}),
                                        **({"batch": True} if batch else {})}) + "\n")

    def bad_reply(self, stage: str | None, role: str, model: str, tag: str, error: str, text: str) -> None:
        """Keep a reply that could not be used (bad_replies.jsonl next to usage.jsonl), to see what was wrong with it."""
        if self.log_path:
            with self.lock, open(self.log_path.with_name("bad_replies.jsonl"), "a") as f:
                f.write(json.dumps({"ts": time.time(), "stage": stage, "role": role, "model": model, "tag": tag,
                                    "error": error, "reply": text}) + "\n")

    def summary(self) -> dict:
        return {"spent_usd": round(self.spent, 4), "spent_this_session_usd": round(self.spent - self.spent_at_start, 4),
                "budget_usd": self.budget, "by_stage": {k: round(v, 4) for k, v in self.by_stage.items()},
                "api_calls": self.calls, "cache_hits": self.cached_calls,
                "by_tag": {k: {kk: (round(vv, 4) if isinstance(vv, float) else vv) for kk, vv in v.items()}
                           for k, v in self.by_tag.items()}}


class DiskCache:
    def __init__(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        self.lock = threading.Lock()
        with sqlite3.connect(self.path) as c:
            c.execute("CREATE TABLE IF NOT EXISTS cache (k TEXT PRIMARY KEY, v TEXT)")

    def get(self, k: str):
        with self.lock, sqlite3.connect(self.path) as c:
            row = c.execute("SELECT v FROM cache WHERE k=?", (k,)).fetchone()
        return json.loads(row[0]) if row else None

    def set(self, k: str, v: Any):
        with self.lock, sqlite3.connect(self.path) as c:
            c.execute("INSERT OR REPLACE INTO cache VALUES (?,?)", (k, json.dumps(v)))


# ------------------------------------------------------------------ JSON helpers

_THINK = re.compile(r"<(think|thought)>.*?</(think|thought)>", re.S)


def parse_json(text: str) -> Any:
    """Robustly parse a JSON object from model output (handles <think>, fences, prose). Every prompt asks
    for one object; an object wrapped in a one-element list ([{...}], seen from Gemini) is unwrapped."""
    v = _parse_json(text)
    if isinstance(v, list) and len(v) == 1 and isinstance(v[0], dict):
        return v[0]
    return v


def json_object(text: str) -> dict:
    """parse_json, and the reply must be one JSON object (every prompt asks for one): anything else, e.g.
    only the list of issues a check was asked to return inside its object, is treated as invalid JSON."""
    v = parse_json(text)
    if not isinstance(v, dict):
        raise ValueError(f"expected one JSON object, got {type(v).__name__}: {json.dumps(v)[:120]}")
    return v


def _parse_json(text: str) -> Any:
    if text is None:
        raise ValueError("empty response")
    t = _THINK.sub("", text).strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t.strip(), flags=re.S)
    try:
        return json.loads(t)
    except json.JSONDecodeError as e:
        err = e
    # the first balanced {...} or [...]; it must begin at the text's first bracket: an object found further on
    # is an inner piece of a reply that was cut off, not the reply
    first = min((i for i in (t.find("{"), t.find("[")) if i >= 0), default=-1)
    for open_c, close_c in (("{", "}"), ("[", "]")):
        start = t.find(open_c)
        if start != first:
            continue
        while start != -1:
            depth, in_str, esc = 0, False, False
            for i in range(start, len(t)):
                ch = t[i]
                if in_str:
                    if esc:
                        esc = False
                    elif ch == "\\":
                        esc = True
                    elif ch == '"':
                        in_str = False
                elif ch == '"':
                    in_str = True
                elif ch == open_c:
                    depth += 1
                elif ch == close_c:
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(t[start:i + 1])
                        except json.JSONDecodeError:
                            break
            break   # only the value at the first bracket counts; anything after a cut-off one is a fragment
    raise ValueError(f"could not parse JSON: {err.msg} at character {err.pos}, near {t[max(0, err.pos - 60):err.pos + 60]!r}")


# ------------------------------------------------------------------ client

class LLM:
    def __init__(self, cfg: dict, c: dict, tracker: CostTracker, cache: DiskCache | None,
                 mock_fn: Callable[[list[dict], str], str] | None = None, local_pool=None,
                 stage: str | None = None, role: str = "writer"):
        self.stage, self.role = stage, role     # what its calls are booked to (usage.jsonl); role also routes local endpoints
        self.c = c
        self._config_dir = cfg.get("_config_dir")
        self.provider = self.c["provider"]
        if self.provider not in {"openai", "gemini", "anthropic", "local", "mock"}:
            raise ValueError(f"Unsupported API provider: {self.provider}")
        self.model = self.c["model"]
        self.tracker = tracker
        self.cache = cache
        self.cache_read = True      # False: always ask the model (answers are still written to the cache)
        self._batch_out = 1500      # output tokens per request assumed for a batch until one has come back
        self._plain_json: set = set()   # tags whose reply shape the API refused to compile: asked in plain JSON mode
        self.mock_fn = mock_fn
        self.client = None
        self.local_pool = local_pool
        if self.provider == "local":
            from .local import LocalPool
            self.local_pool = local_pool or LocalPool(cfg)
            self.local_key = load_secrets(self.c.get("api_env"), cfg.get("_config_dir")).get("local_api_key")
        elif self.provider == "anthropic":
            import anthropic
            secrets = load_secrets(self.c.get("api_env"), cfg.get("_config_dir"))
            key = secrets.get("anthropic_api_key") or secrets.get("claude_api_key")
            if not key:
                raise RuntimeError(f"No API key for provider 'anthropic' (anthropic_api_key). Check api_env path "
                                   f"({self.c.get('api_env')}) or the ANTHROPIC_API_KEY environment variable.")
            self.client = anthropic.Anthropic(api_key=key, base_url=self.c.get("base_url"),
                                              timeout=self.c["timeout"], max_retries=0)
        elif self.provider != "mock":
            from openai import OpenAI
            secrets = load_secrets(self.c.get("api_env"), cfg.get("_config_dir"))
            if self.provider == "openai":
                key, base = secrets.get("openai_api_key"), self.c.get("base_url")
            else:
                key, base = secrets.get("gemini_api_key"), self.c.get("base_url") or GEMINI_BASE
            if not key:
                raise RuntimeError(f"No API key for provider '{self.provider}'. Check api_env path "
                                   f"({self.c.get('api_env')}) or environment variables.")
            self.client = OpenAI(api_key=key, base_url=base, timeout=self.c["timeout"], max_retries=0)

    @property
    def name(self) -> str:
        return f"{self.provider}:{self.model}"

    def _cost(self, pin: int, pout: int) -> float:
        p = self.c.get("pricing") or {}
        long = p.get("long_context")   # e.g. Claude Haiku 5.5: higher rates once a prompt exceeds 100K tokens
        if long and pin > int(long.get("threshold_tokens", 0)):
            p = long
        return pin / 1e6 * float(p.get("input_per_m", 0)) + pout / 1e6 * float(p.get("output_per_m", 0))

    def _key(self, messages: list[dict], json_out: bool, temperature: float, max_tokens: int) -> str:
        return hashlib.sha256(json.dumps([self.provider, self.model, messages, json_out, temperature, max_tokens,
                                          self.c.get("reasoning_effort"), self.c.get("extra_body") or {}],
                                         sort_keys=True).encode()).hexdigest()

    def chat(self, messages: list[dict], *, json_out: bool = True, tag: str = "",
             max_tokens: int | None = None, temperature: float | None = None,
             use_cache: bool = True, schema: dict | None = None) -> Any:
        """schema (schemas.py): the JSON shape of the reply, enforced by the API on models that support it. It is not
        part of the cache key: an answer already cached for the same prompt is still that prompt's answer."""
        temperature = self.c["temperature"] if temperature is None else temperature
        max_tokens = max_tokens or self.c["max_tokens"]
        pid = prompt_of(messages)          # the template behind the call (prompts.Prompt), recorded with its usage
        if self.provider == "local":
            return self._local_chat(messages, json_out, tag, max_tokens, temperature, use_cache, pid)
        key = self._key(messages, json_out, temperature, max_tokens)
        if use_cache and self.cache and self.cache_read:
            hit = self.cache.get(key)
            try:
                val = (json_object(hit["text"]) if json_out else hit["text"]) if hit is not None else None
            except ValueError:   # a cached reply that is not one JSON object: ask again
                val = None
            if val is not None:
                self.tracker.add(self.stage, self.role, self.model, tag, hit.get("pin", 0), hit.get("pout", 0),
                                 self._cost(hit.get("pin", 0), hit.get("pout", 0)), 0.0, True, prompt=pid)
                return val

        msgs = list(messages)
        if tag in self._plain_json:
            schema = None
        last_err, unusable = None, False
        for attempt in range(self.c["max_retries"] + 1):
            self.tracker.check(self.stage)   # before every paid call, retries included: the total and this stage
            t0 = time.time()
            try:
                text, pin, pout = self._call(msgs, json_out, max_tokens, temperature, schema)
            except (BudgetExceeded, QuotaExhausted):
                raise
            except Refused as e:   # paid for, recorded, not retried
                self.tracker.add(self.stage, self.role, self.model, tag, e.pin, e.pout, self._cost(e.pin, e.pout), time.time() - t0, False,
                                 prompt=pid)
                raise
            except Truncated as e:   # paid for, recorded; asked again with room for the whole reply
                self.tracker.add(self.stage, self.role, self.model, tag, e.pin, e.pout, self._cost(e.pin, e.pout), time.time() - t0, False,
                                 prompt=pid)
                last_err, unusable = e, True
                if max_tokens >= MAX_OUTPUT_TOKENS:
                    raise UnusableReply(f"{self.name}: the reply did not fit in {max_tokens} output tokens (tag={tag})") from e
                max_tokens = min(max_tokens * 2, MAX_OUTPUT_TOKENS)
                continue
            except Exception as e:  # network / rate limit / server errors
                last_err, unusable = e, False
                low = str(e).lower()
                if schema is not None and (any(k in low for k in ("too complex", "compilation", "compiled grammar")) or
                                           ("schema" in low and any(k in low for k in ("invalid", "unsupported", "not supported")))):
                    # the API could not compile the reply's JSON shape (a wide rows item, say): ask again in plain JSON
                    # mode, whose prompt describes the same shape; the reply is checked as before (no charge for a 400)
                    print(f"[llm] {self.name}: structured output refused ({str(e)[:160]}); asking in plain JSON mode (tag={tag})", flush=True)
                    schema = None
                    self._plain_json.add(tag)      # the same shape would be refused again: not sent for this tag any more
                    continue
                if "per_day" in str(e).lower() or "PerDay" in str(e):
                    raise QuotaExhausted(f"{self.name}: daily request quota used up: {str(e)[:300]}") from e
                if any(k in str(e) for k in FATAL_ERRORS):
                    raise RuntimeError(f"{self.name}: account/key problem, not retrying: {e}") from e
                if ("context" in str(e).lower() and "length" in str(e).lower()) or "prompt is too long" in str(e):
                    raise
                time.sleep(min(60, 2 ** attempt * 2))
                continue
            self.tracker.add(self.stage, self.role, self.model, tag, pin, pout, self._cost(pin, pout), time.time() - t0, False,
                             prompt=pid)
            if json_out:
                try:
                    val = json_object(text)
                except ValueError as e:
                    last_err, unusable = e, True
                    self.tracker.bad_reply(self.stage, self.role, self.model, tag, str(e), text)
                    msgs = messages + [{"role": "assistant", "content": text[:4000]},
                                       {"role": "user", "content": f"Your reply was not one valid JSON object ({e}). "
                                        "Return ONLY the JSON object the instructions describe, nothing else."}]
                    continue
            else:
                val = text
            if use_cache and self.cache:
                try:
                    self.cache.set(key, {"text": text, "pin": pin, "pout": pout})
                except Exception as e:   # a locked or full cache must never cost a second API call
                    print(f"[llm] cache write failed ({str(e)[:80]}); the answer is used without caching", flush=True)
            return val
        raise (UnusableReply if unusable else RuntimeError)(f"LLM call failed after retries ({self.name}, tag={tag}): {last_err}")

    TOOL_STEPS = 8        # tool calls one request may make before it is asked for its answer

    def chat_tools(self, messages: list[dict], tools: list, *, tag: str = "", log: Callable[[str], None] | None = None,
                   max_steps: int | None = None) -> tuple[dict, list[dict]]:
        """One request that may call tools (tools.Tool) before it answers with one JSON object: the model asks for a
        tool, sees its result, and so on; after `max_steps` calls it is asked for its answer without tools. Returns
        (answer, trace), the trace being each call with its arguments and the start of its result. Every step is a
        paid call, checked against the budget and booked like any other. A provider that cannot call tools is asked
        the prompt alone (trace empty). The answer is cached by the prompt and the tools' names."""
        if self.provider not in ("anthropic", "mock") or not tools:
            return self.chat(messages, tag=tag), []
        pid, steps = prompt_of(messages), max_steps or self.TOOL_STEPS
        by_name = {t.name: t for t in tools}
        key = self._key(list(messages) + [{"role": "tools", "content": sorted(by_name)}], True, 0.0, self.c["max_tokens"])
        if self.cache and self.cache_read and (hit := self.cache.get(key)) is not None:
            self.tracker.add(self.stage, self.role, self.model, tag, hit.get("pin", 0), hit.get("pout", 0),
                             self._cost(hit.get("pin", 0), hit.get("pout", 0)), 0.0, True, prompt=pid)
            return json_object(hit["text"]), hit.get("trace") or []
        trace, pin_all, pout_all = [], 0, 0
        if self.provider == "anthropic":
            kw = self._anthropic_params(messages, True, self.c["max_tokens"])
            kw["tools"] = [t.spec() for t in tools]
            conv = kw["messages"]
        else:
            conv = list(messages)
        text = ""
        for step in range(steps + 2):
            last = step >= steps
            self.tracker.check(self.stage)
            t0 = time.time()
            if self.provider == "mock":
                if last:
                    conv.append({"role": "user", "content": "No more tool calls: give your answer now."})
                reply = json_object(self.mock_fn(conv, "tools"))
                pin, pout = sum(len(str(m["content"])) // 4 for m in conv), len(json.dumps(reply)) // 4
                calls = [] if last or "tool" not in reply else [("m%d" % step, reply["tool"], reply.get("input") or {})]
                text = "" if calls else json.dumps(reply)
            else:
                if last:
                    kw["tool_choice"] = {"type": "none"}
                r = self.client.with_options(max_retries=5).messages.create(**kw)
                u = r.usage
                pin = (u.input_tokens or 0) + (u.cache_creation_input_tokens or 0) + (u.cache_read_input_tokens or 0)
                pout = u.output_tokens or 0
                if r.stop_reason == "refusal":
                    self.tracker.add(self.stage, self.role, self.model, tag, pin, pout, self._cost(pin, pout), time.time() - t0,
                                     False, prompt=pid)
                    raise Refused(f"{self.name} declined the request (tag={tag})", pin, pout)
                calls = [(b.id, b.name, b.input) for b in r.content if b.type == "tool_use"] if r.stop_reason == "tool_use" else []
                text = "".join(b.text for b in r.content if b.type == "text")
            self.tracker.add(self.stage, self.role, self.model, tag, pin, pout, self._cost(pin, pout), time.time() - t0, False,
                             prompt=pid)
            pin_all, pout_all = pin_all + pin, pout_all + pout
            if not calls:
                try:
                    value = json_object(text)
                except ValueError:
                    if step >= steps + 1:
                        raise UnusableReply(f"{self.name}: no JSON answer after the tool calls (tag={tag})")
                    steps = step                       # ask once more, for the answer only
                    note = "Your reply was not one JSON object. Reply with the JSON object only."
                    if self.provider == "anthropic":
                        conv += [{"role": "assistant", "content": r.content}, {"role": "user", "content": note}]
                    else:
                        conv += [{"role": "assistant", "content": text or "(no answer)"}, {"role": "user", "content": note}]
                    continue
                if self.cache:
                    self.cache.set(key, {"text": text, "pin": pin_all, "pout": pout_all, "trace": trace})
                return value, trace
            results = []
            for cid, name, args in calls:
                tool = by_name.get(name)
                out, err = tool.run(args or {}) if tool else (f"error: no tool {name}", True)
                trace.append({"tool": name, "input": args, "result": out[:300], "error": err})
                if log:
                    log(f"[tools] {tag}: {name}({json.dumps(args, ensure_ascii=False)[:160]}) -> {out[:120]!r}")
                results.append((cid, name, out, err))
            if self.provider == "anthropic":     # the turn as it came, thinking blocks included, then every result
                conv += [{"role": "assistant", "content": r.content},
                         {"role": "user", "content": [{"type": "tool_result", "tool_use_id": cid, "content": out,
                                                       **({"is_error": True} if err else {})} for cid, _, out, err in results]}]
            else:
                conv += [{"role": "assistant", "content": json.dumps(reply)},
                         {"role": "user", "content": "\n\n".join(f"TOOL RESULT {name}:\n{out}" for _, name, out, _ in results)}]
        raise UnusableReply(f"{self.name}: no answer within {steps} tool calls (tag={tag})")

    def _local_chat(self, messages, json_out, tag, max_tokens, temperature, use_cache, pid: str = ""):
        from .local import completion, LocalRequestError

        def request(entry, url, headers, model):
            payload = {"model": model, "messages": messages, "max_tokens": max_tokens,
                       "temperature": temperature}
            if json_out and self.c.get("json_mode", True):
                payload["response_format"] = {"type": "json_object"}
            extra = self.c.get("extra_body") or {}
            if set(extra) & {"model", "messages", "stream"}:
                raise LocalRequestError("extra_body cannot override model, messages or stream")
            payload.update(extra)
            # Endpoint identity is stable even if its managed tunnel gets another port.
            # revision disambiguates different weights served under the same model ID.
            cache_key = hashlib.sha256(json.dumps(
                ["local", entry["_key"], entry.get("revision", ""), payload], sort_keys=True).encode()).hexdigest()
            if use_cache and self.cache and self.cache_read:
                hit = self.cache.get(cache_key)
                try:
                    val = (json_object(hit["text"]) if json_out else hit["text"]) if hit is not None else None
                except ValueError:   # a cached reply that is not one JSON object: ask again
                    val = None
                if val is not None:
                    self.tracker.add(self.stage, self.role, hit["model"], tag, hit["pin"], hit["pout"], 0, 0, True,
                                     endpoint=entry["_key"], provider="local", prompt=pid)
                    return val
            for attempt in range(self.c["max_retries"] + 1):
                t0 = time.time()
                result = completion(url, headers, payload, self.c["timeout"])
                try:
                    text = result["choices"][0]["message"].get("content") or ""
                    actual_model = result.get("model") or model
                    usage = result.get("usage") or {}
                    pin = int(usage.get("prompt_tokens") or 0)
                    pout = max(int(usage.get("completion_tokens") or 0), int(usage.get("total_tokens") or 0) - pin)
                except (KeyError, IndexError, TypeError, ValueError) as exc:
                    raise LocalRequestError("Malformed chat completion response from local server") from exc
                self.tracker.add(self.stage, self.role, actual_model, tag, pin, pout, 0, time.time() - t0, False,
                                 endpoint=entry["_key"], provider="local", prompt=pid)
                try:
                    value = json_object(text) if json_out else text
                except ValueError as exc:
                    self.tracker.bad_reply(self.stage, self.role, actual_model, tag, str(exc), text)
                    if attempt == self.c["max_retries"]:
                        raise UnusableReply(f"{self.name}: did not return valid JSON after repair attempts (tag={tag}): {exc}")
                    payload["messages"] = messages + [{"role": "assistant", "content": text[:4000]},
                        {"role": "user", "content": f"Return ONLY valid JSON, without commentary ({exc})."}]
                    continue
                # Do not cache a response under a different discovered model's identity.
                if use_cache and self.cache and actual_model == model:
                    self.cache.set(cache_key, {"text": text, "pin": pin, "pout": pout, "model": actual_model})
                return value

        return self.local_pool.run(self.role, self.model, self.local_key, request)

    def _call(self, messages, json_out, max_tokens, temperature, schema=None):
        if self.provider == "mock":
            text = self.mock_fn(messages, "json" if json_out else "text")
            return text, sum(len(m["content"]) // 4 for m in messages), len(text) // 4
        if self.provider == "anthropic":
            return self._anthropic_call(messages, json_out, max_tokens, schema)
        kw = self._openai_params(messages, json_out, max_tokens, temperature, schema)
        try:
            r = self.client.chat.completions.create(**kw)
        except Exception as e:
            # Some reasoning models reject temperature; retry once without it.
            if "temperature" in str(e) and "temperature" in kw:
                kw.pop("temperature")
                r = self.client.chat.completions.create(**kw)
            else:
                raise
        text = r.choices[0].message.content or ""
        u = r.usage
        pin = getattr(u, "prompt_tokens", 0) or 0
        total = getattr(u, "total_tokens", 0) or 0
        pout = max(getattr(u, "completion_tokens", 0) or 0, total - pin)  # includes thinking tokens
        if getattr(r.choices[0], "finish_reason", None) == "length":
            raise Truncated(f"{self.name}: reply cut off at {max_tokens} output tokens", pin, pout)
        return text, pin, pout

    def _openai_params(self, messages, json_out, max_tokens, temperature, schema=None) -> dict[str, Any]:
        """A chat-completions request (openai, gemini): the reply's JSON shape as a strict json_schema when a schema is
        given (schemas.py: every property required, no other properties), else JSON mode."""
        kw: dict[str, Any] = {"model": self.model, "messages": [{"role": m["role"], "content": m["content"]} for m in messages]}
        reasoning = self.c.get("reasoning_effort")
        if self.provider == "openai" and reasoning:
            kw["reasoning_effort"] = reasoning
            kw["max_completion_tokens"] = max_tokens
        elif self.provider == "openai":
            kw["max_completion_tokens"] = max_tokens
            kw["temperature"] = temperature
        else:
            kw["max_tokens"] = max_tokens
            kw["temperature"] = temperature
            if self.provider == "gemini" and reasoning:
                kw["reasoning_effort"] = reasoning  # Gemini OpenAI-compat: low | medium | high
        if json_out and self.c.get("json_mode", True):
            kw["response_format"] = {"type": "json_schema", "json_schema": {"name": "reply", "schema": schema, "strict": True}} \
                if schema else {"type": "json_object"}
        if self.c.get("extra_body"):
            kw["extra_body"] = self.c["extra_body"]
        return kw

    def _anthropic_params(self, messages, json_out, max_tokens, schema=None) -> dict[str, Any]:
        system, msgs = _to_anthropic(messages)
        if json_out and self.c.get("json_mode", True):
            system = f"{system}\n\n{JSON_ONLY}" if system else JSON_ONLY
        kw: dict[str, Any] = {"model": self.model, "max_tokens": max_tokens, "messages": msgs}
        if system:
            kw["system"] = system
        config = {"effort": self.c["reasoning_effort"]} if self.c.get("reasoning_effort") else {}
        if schema and json_out and self.c.get("json_mode", True):
            config["format"] = {"type": "json_schema", "schema": schema}
        if config:
            kw["output_config"] = config
        return kw

    # ---- Batches: half the price of every token, answers within 24 hours (usually much sooner). anthropic: Message
    # Batches; openai: the Batch API (a JSONL file of chat completions); gemini: the same requests through its
    # OpenAI-compatible batches, whose input file is uploaded and whose results are read with the google-genai SDK.
    def batch_unavailable(self) -> str:
        """Why this model cannot send batches ('' when it can)."""
        if not self.cache or not self.cache_read:
            return "answers are not read from the cache in this job"
        if batch_capable(self.provider):
            return ""
        if self.provider == "gemini":
            return "the google-genai package is not installed (pip install google-genai)"
        return f"provider {self.provider} has no batch API"

    @property
    def can_batch(self) -> bool:
        return not self.batch_unavailable()

    def batch_prefill(self, prompts: list[tuple[list[dict], str]], pending: Path, log: Callable[[str], None],
                      schema: dict | None = None) -> int:
        """Ask these prompts ((messages, tag)) in one batch and put the answers in the cache, under the keys chat() looks
        up: the normal calls then find them there. A prompt with no good answer is simply not cached and is asked live.
        Only as many as the budget has room for are sent; returns how many were held back. `pending` names the batch
        until its answers are in, so a job stopped while waiting collects it next time instead of paying twice."""
        self.batch_collect(pending, log)
        temperature, max_tokens = self.c["temperature"], self.c["max_tokens"]
        todo: dict[str, tuple[list[dict], str]] = {}
        for messages, tag in prompts:
            key = self._key(messages, True, temperature, max_tokens)
            if self.cache.get(key) is None:
                todo[key] = (messages, tag)
        room = self.tracker.room(self.stage)   # the total's and this stage's
        n = sum(len(str(m["content"])) for ms, _ in todo.values() for m in ms) / 4 / max(1, len(todo))    # tokens per prompt
        each = self._cost(int(n), self._batch_out) * BATCH_DISCOUNT
        held = 0
        if each and room / each < len(todo):
            fits = max(0, int(room / each))
            log(f"[batch] the budget has room for about {fits} of {len(todo)} requests; the rest wait")
            held, todo = len(todo) - fits, dict(list(todo.items())[:fits])
        if not todo:
            return held
        if self.provider in ("anthropic", "openai") and not self.c.get("json_mode", True):
            schema = None
        if schema is not None and any(t in self._plain_json for _, t in todo.values()):
            schema = None                      # the API refused this shape before: plain JSON mode
        batch_id = (self._anthropic_batch(todo, max_tokens, schema) if self.provider == "anthropic"
                    else self._openai_batch(todo, max_tokens, temperature, schema))
        pending.write_text(json.dumps({"id": batch_id, "provider": self.provider, "tags": {k: t for k, (_, t) in todo.items()},
                                       "prompts": {k: prompt_of(ms) for k, (ms, _) in todo.items()}}))
        log(f"[batch] {len(todo)} requests sent to {self.name} as {batch_id}; half price, usually within the hour")
        self.batch_collect(pending, log)
        return held

    def _anthropic_batch(self, todo: dict, max_tokens: int, schema) -> str:
        extra = self.c.get("extra_body") or {}
        requests = [{"custom_id": k, "params": {**self._anthropic_params(ms, True, max_tokens, schema), **extra}} for k, (ms, _) in todo.items()]
        return self.client.with_options(max_retries=5).messages.batches.create(requests=requests).id

    def _openai_batch(self, todo: dict, max_tokens: int, temperature: float, schema) -> str:
        """One JSONL file of chat-completion requests (the same parameters as a live call), uploaded and sent."""
        lines = []
        for k, (ms, _) in todo.items():
            kw = self._openai_params(ms, True, max_tokens, temperature, schema)
            body = {**{x: v for x, v in kw.items() if x != "extra_body"}, **(kw.get("extra_body") or {})}
            lines.append(json.dumps({"custom_id": k, "method": "POST", "url": "/v1/chat/completions", "body": body}))
        data = ("\n".join(lines) + "\n").encode()
        if self.provider == "gemini":          # the OpenAI-compatible endpoint creates and tracks the batch, not the file
            from google import genai
            from google.genai import types
            up = self._genai().files.upload(file=_BytesFile(data, "batch.jsonl"),
                                            config=types.UploadFileConfig(display_name="sragent batch", mime_type="jsonl"))
            file_id = up.name
        else:
            file_id = self.client.with_options(max_retries=5).files.create(file=("batch.jsonl", data), purpose="batch").id
        return self.client.with_options(max_retries=5).batches.create(input_file_id=file_id, endpoint="/v1/chat/completions",
                                                                       completion_window="24h").id

    def _genai(self):
        from google import genai
        key = load_secrets(self.c.get("api_env"), self._config_dir).get("gemini_api_key")
        return genai.Client(api_key=key)

    def answered(self, messages: list[dict]) -> bool:
        """Whether chat() would find this prompt's answer in the cache (a batch answer, or an earlier call)."""
        return self.cache is not None and self.cache.get(self._key(messages, True, self.c["temperature"], self.c["max_tokens"])) is not None

    def batch_collect(self, pending: Path, log: Callable[[str], None], poll: float = 30.0) -> None:
        """Wait for the pending batch, if there is one, and take its answers: paid, recorded, and cached when usable."""
        if not pending.exists():
            return
        info = json.loads(pending.read_text())
        results = (self._anthropic_results if info.get("provider", "anthropic") == "anthropic" else self._openai_results)(info, log, poll)
        ok, outs = 0, []
        for custom_id, text, pin, pout, problem in results:
            tag = info["tags"].get(custom_id, "")
            self.tracker.add(self.stage, self.role, self.model, tag, pin, pout, self._cost(pin, pout) * BATCH_DISCOUNT, 0.0, False,
                             batch=True, prompt=(info.get("prompts") or {}).get(custom_id, ""))
            outs.append(pout)
            try:
                if problem:
                    raise ValueError(problem)
                json_object(text)
            except ValueError as e:
                self.tracker.bad_reply(self.stage, self.role, self.model, tag, str(e), text)
                continue
            self.cache.set(custom_id, {"text": text, "pin": pin, "pout": pout})
            ok += 1
        if outs:
            self._batch_out = int(sum(outs) / len(outs))
        pending.unlink()
        log(f"[batch] {info['id']}: {ok} of {len(info['tags'])} usable answers; any others are asked live")

    def _anthropic_results(self, info: dict, log, poll: float):
        """(custom_id, text, input tokens, output tokens, why it is unusable or '') for each answered request."""
        client = self.client.with_options(max_retries=5).messages.batches
        last = None
        while (b := client.retrieve(info["id"])).processing_status != "ended":
            done = b.request_counts.succeeded + b.request_counts.errored + b.request_counts.expired + b.request_counts.canceled
            if done != last:
                log(f"[batch] {info['id']}: {done} of {done + b.request_counts.processing} answered")
                last = done
            time.sleep(poll)
        for r in client.results(info["id"]):
            if r.result.type != "succeeded":
                continue
            msg = r.result.message
            u = msg.usage
            pin = (u.input_tokens or 0) + (u.cache_creation_input_tokens or 0) + (u.cache_read_input_tokens or 0)
            yield (r.custom_id, "".join(b.text for b in msg.content if b.type == "text"), pin, u.output_tokens or 0,
                   "" if msg.stop_reason == "end_turn" else f"stopped: {msg.stop_reason}")

    def _openai_results(self, info: dict, log, poll: float):
        """The same for the Batch API (openai) and Gemini's OpenAI-compatible batches: one JSON line per request."""
        client = self.client.with_options(max_retries=5).batches
        last = None
        while (b := client.retrieve(info["id"])).status not in ("completed", "failed", "expired", "cancelled"):
            rc = getattr(b, "request_counts", None)
            done = (getattr(rc, "completed", 0) or 0) + (getattr(rc, "failed", 0) or 0) if rc else None
            if done is not None and done != last:
                log(f"[batch] {info['id']}: {done} of {getattr(rc, 'total', 0) or '?'} answered")
                last = done
            time.sleep(poll)
        if b.status != "completed" or not b.output_file_id:
            log(f"[batch] {info['id']}: {b.status}; its requests are asked live")
            return
        text = (self._genai().files.download(file=b.output_file_id).decode("utf-8") if self.provider == "gemini"
                else self.client.with_options(max_retries=5).files.content(b.output_file_id).text)
        for line in text.splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            resp = row.get("response") or {}
            if resp.get("status_code") != 200:
                continue
            body = resp.get("body") or {}
            choice = (body.get("choices") or [{}])[0]
            u = body.get("usage") or {}
            pin = int(u.get("prompt_tokens") or 0)
            pout = max(int(u.get("completion_tokens") or 0), int(u.get("total_tokens") or 0) - pin)
            yield (row.get("custom_id"), (choice.get("message") or {}).get("content") or "", pin, pout,
                   "" if choice.get("finish_reason") in ("stop", None) else f"stopped: {choice.get('finish_reason')}")

    def _anthropic_call(self, messages, json_out, max_tokens, schema=None):
        """Claude Messages API. Thinking is left at the model default (adaptive) and its depth is set
        with reasoning_effort (low | medium | high | xhigh | max). temperature is not sent: current
        Claude models (Haiku 5.5, Sonnet 5.5, Opus 5.5) reject non-default sampling values."""
        kw = self._anthropic_params(messages, json_out, max_tokens, schema)
        if self.c.get("extra_body"):
            kw["extra_body"] = self.c["extra_body"]
        fallbacks = self.c.get("fallbacks")
        if fallbacks:
            # Server-side refusal fallback: "default" routes by refusal category; a list names the models.
            beta = "server-side-fallback-2026-07-01" if fallbacks == "default" else "server-side-fallback-2026-06-01"
            r = self.client.beta.messages.create(betas=[beta], fallbacks=fallbacks, **kw)
        else:
            r = self.client.messages.create(**kw)
        u = r.usage
        pin = (u.input_tokens or 0) + (u.cache_creation_input_tokens or 0) + (u.cache_read_input_tokens or 0)
        if r.stop_reason == "refusal":
            d = r.stop_details
            raise Refused(f"{self.name} declined the request (refusal, category "
                          f"{getattr(d, 'category', None)}): {getattr(d, 'explanation', '')}", pin, u.output_tokens or 0)
        text = "".join(b.text for b in r.content if b.type == "text")
        if r.stop_reason == "max_tokens":
            raise Truncated(f"{self.name}: reply cut off at {max_tokens} output tokens", pin, u.output_tokens or 0)
        return text, pin, u.output_tokens or 0   # output_tokens includes thinking

    def map(self, fn: Callable, items: list, concurrency: int | None = None) -> list:
        """Run fn over items with a thread pool (keeps order)."""
        n = concurrency or self.c.get("concurrency", 4)
        if n <= 1 or len(items) <= 1:
            return [fn(x) for x in items]
        with ThreadPoolExecutor(max_workers=n) as ex:
            try:
                return list(ex.map(fn, items))
            except BaseException:
                # Wake indefinitely waiting local workers before executor shutdown joins them.
                if self.local_pool is not None:
                    self.local_pool.close()
                raise


def batch_capable(provider: str) -> bool:
    """Whether a provider's calls can go through its batch API here (gemini: with the google-genai package)."""
    if provider == "gemini":
        try:
            import google.genai  # noqa: F401
            return True
        except ImportError:
            return False
    return provider in ("anthropic", "openai")


class _BytesFile:
    """In-memory bytes with a name, for an upload that wants a file."""

    def __init__(self, data: bytes, name: str):
        import io
        self._b, self.name = io.BytesIO(data), name

    def read(self, *a):
        return self._b.read(*a)

    def seek(self, *a):
        return self._b.seek(*a)

    def tell(self):
        return self._b.tell()


def _to_anthropic(messages: list[dict]) -> tuple[str, list[dict]]:
    """Chat Completions messages -> (system, Messages API messages). System messages become the
    top-level system prompt; image_url parts become image blocks."""
    system, out = [], []
    for m in messages:
        if m["role"] == "system":
            system.append(m["content"] if isinstance(m["content"], str)
                          else "".join(p.get("text", "") for p in m["content"]))
            continue
        content = m["content"]
        if isinstance(content, list):
            blocks = []
            for part in content:
                if part.get("type") == "image_url":
                    url = part["image_url"]["url"]
                    hit = re.match(r"data:([^;]+);base64,(.*)", url, re.S)
                    src = ({"type": "base64", "media_type": hit.group(1), "data": hit.group(2)} if hit
                           else {"type": "url", "url": url})
                    blocks.append({"type": "image", "source": src})
                else:
                    blocks.append(part)
            content = blocks
        out.append({"role": m["role"], "content": content})
    return "\n\n".join(system), out


class LLMHub:
    """One client per (stage, role), sharing a tracker, a cache and (for local models) one endpoint pool."""

    def __init__(self, cfg: dict, run_dir: str | Path, mock_fn=None):
        self.cfg = cfg
        from .config import budget_limits
        self.tracker = CostTracker(budget_limits(cfg), Path(run_dir) / "usage.jsonl")
        self.cache = DiskCache(Path(cfg.get("cache_dir", ".cache")) / "llm_cache.sqlite")
        self.mock_fn = mock_fn
        self.cache_read = True      # False: always ask the model (answers are still written to the cache)
        self._clients: dict[tuple, LLM] = {}
        self._local_pool = None
        self._client_lock = threading.Lock()

    def model(self, stage: str | None, role: str = "writer") -> LLM:
        """The client of one stage and role (config.model_for); stage None: models.default."""
        with self._client_lock:
            if (stage, role) not in self._clients:
                c = model_for(self.cfg, stage, role)
                if c["provider"] == "local" and self._local_pool is None:
                    from .local import LocalPool
                    self._local_pool = LocalPool(self.cfg)
                client = LLM(self.cfg, c, self.tracker, self.cache, self.mock_fn, self._local_pool, stage=stage, role=role)
                client.cache_read = self.cache_read
                self._clients[(stage, role)] = client
            return self._clients[(stage, role)]

    def close(self):
        if self._local_pool is not None:
            self._local_pool.close()
