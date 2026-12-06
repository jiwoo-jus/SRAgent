"""API configuration and transport checks without paid requests."""
from pathlib import Path
from types import SimpleNamespace
import sys
import pytest
from sragent.config import EVAL_ROLES, MODEL_STAGES, load_config, model_for
from sragent.stagespec import roles_of
from sragent.llm import LLM, CostTracker

ROOT = Path(__file__).resolve().parents[1]

@pytest.mark.parametrize("provider", ["openai", "gemini"])
def test_api_transport(provider, monkeypatch):
    calls = {}
    def create(**kwargs):
        calls["request"] = kwargs
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))],
                               usage=SimpleNamespace(prompt_tokens=10, completion_tokens=3, total_tokens=13))
    def client(**kwargs):
        calls["client"] = kwargs
        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=client))
    monkeypatch.setenv(provider.upper() + "_API_KEY", "test-only-key")
    cfg = load_config(None, {"llm_defaults": {"api_env": None},
                             "models": {"default": {"writer": {"provider": provider, "model": "test-model", "pricing": {"input_per_m": 0, "output_per_m": 0}}}}})
    llm = LLM(cfg, model_for(cfg, None), CostTracker(1), None)
    assert llm.chat([{"role": "user", "content": "Return JSON"}]) == {"ok": True}
    assert calls["client"]["api_key"] == "test-only-key"
    assert calls["request"]["model"] == "test-model"
    assert calls["request"]["response_format"] == {"type": "json_object"}
    if provider == "gemini":
        assert calls["client"]["base_url"].startswith("https://generativelanguage.googleapis.com/")

def test_unsupported_provider():
    cfg = load_config(None, {"models": {"default": {"writer": {"provider": "unsupported", "model": "x", "pricing": {"input_per_m": 0, "output_per_m": 0}}}}})
    assert model_for(load_config(None, {"models": {"default": {"writer": {"provider": "unsupported", "model": "gpt-6.1-sol"}}}}), None)["provider"] \
        == "unsupported"   # a provider written in the cell wins over the catalog's
    with pytest.raises(ValueError, match="Unsupported API provider"):
        LLM(cfg, model_for(cfg, None), CostTracker(1), None)
    with pytest.raises(ValueError, match="unknown settings: llm_defaults.model"):   # models are chosen under models:
        load_config(None, {"llm_defaults": {"model": "gpt-6.1-sol"}})

def test_example_configs():
    runs = [p for kind in ("benchmark", "review") for p in (ROOT / "configs" / kind).rglob("*.yaml") if p.name not in ("topic.yaml", "report_plan.yaml")]
    assert runs
    for path in runs:
        cfg = load_config(path)
        assert Path(cfg["llm_defaults"]["api_env"]).parent == ROOT
        assert cfg["run_dir"] == "runs/" + str(path.relative_to(ROOT / "configs").with_suffix(""))   # derived
        assert ROOT / cfg["local"]["endpoints_file"] == ROOT / "local_endpoints.yaml"   # project root
        providers = {"openai", "gemini", "anthropic", "local"}
        cells = [model_for(cfg, s, r) for s in MODEL_STAGES for r in roles_of(s)] + [model_for(cfg, None, r) for r in EVAL_ROLES]
        for c in cells:                                            # every cell resolves to a known provider and price
            assert c["provider"] in providers and c.get("pricing") is not None
        import yaml
        assert not any("models" in str(i) for i in (yaml.safe_load(path.read_text()) or {}).get("include") or []), \
            f"{path} includes a model file; models are chosen in the run file (configs/models.yaml is the catalog)"
        for c in cells:
            if c["provider"] != "local":                          # every API model has a price (budget guard)
                assert c["model"] in cfg["_catalog"], f"{path}: {c['model']} is not in configs/models.yaml"


def test_model_catalog(tmp_path):
    """Run files choose models by name; provider and price come from the catalog unless written."""
    import pytest
    import yaml
    from sragent.ui.configs import Library
    (tmp_path / "configs" / "review" / "t").mkdir(parents=True)
    (tmp_path / "configs" / "models.yaml").write_text((ROOT / "configs/models.yaml").read_text())
    (tmp_path / "configs" / "review" / "t" / "topic.yaml").write_text((ROOT / "configs/review/_template/topic.yaml").read_text())
    run = tmp_path / "configs" / "review" / "t" / "run.yaml"
    base = {"include": ["topic.yaml"], "models_file": "../../models.yaml",
            "models": {"default": {"writer": {"model": "claude-haiku-5-5", "reasoning_effort": "low"}},
                       "extract": {"writer": "gemini-3.8-flash"}},
            "eval": {"models": {"judge": "claude-sonnet-5-5", "judge2": {"model": "gemma-4-31b-it", "pricing": {"input_per_m": 1, "output_per_m": 2}}}}}
    run.write_text(yaml.safe_dump(base))
    cfg = load_config(run)
    a, j, j2, ex = model_for(cfg, None), model_for(cfg, None, "judge"), model_for(cfg, None, "judge2"), model_for(cfg, "extract")
    assert (a["provider"], a["pricing"]["long_context"]["threshold_tokens"]) == ("anthropic", 100000)
    assert j["provider"] == "anthropic" and j["pricing"] == {"input_per_m": 2.0, "output_per_m": 10.0}   # not Haiku's tiers
    assert j2["provider"] == "gemini" and j2["pricing"] == {"input_per_m": 1, "output_per_m": 2}         # written price wins
    assert (ex["provider"], ex["model"], ex["reasoning_effort"], ex["pricing"]["input_per_m"]) == ("gemini", "gemini-3.8-flash", "low", 0.75)
    run.write_text(yaml.safe_dump({**base, "models": {**base["models"], "rob": {"verifier": "not-in-catalog"}}}))
    with pytest.raises(ValueError, match="not in the model catalog"):
        load_config(run)
    run.write_text(yaml.safe_dump(base))
    lib = Library(tmp_path / "configs")
    cat = (tmp_path / "configs" / "models.yaml").read_text()
    without_sonnet = yaml.safe_dump({"models": {k: v for k, v in yaml.safe_load(cat)["models"].items() if k != "claude-sonnet-5-5"}})
    r = lib.check("configs/models.yaml", without_sonnet)
    assert not r["ok"] and any("claude-sonnet-5-5 is still used" in e for e in r["errors"])
    assert {m["name"] for m in lib.catalog_models()} >= {"claude-haiku-5-5", "gemini-3.8-flash"}
    import os
    cwd = os.getcwd()
    os.chdir(tmp_path)                                           # the New review form writes a run file that loads
    try:
        res = lib.new_topic({"key": "new_t", "question": "Q?", "seed_eligibility": "Include X.", "agent_model": "claude-haiku-5-5",
                             "agent_effort": "medium", "budget_usd": 3})
        c = load_config(tmp_path / res["path"])
        w = model_for(c, "extract")
        assert w["model"] == "claude-haiku-5-5" and w["reasoning_effort"] == "medium"
        assert w["pricing"]["input_per_m"] == 0.1 and res["check"]["ok"]
        assert c["pipeline"]["fulltext_unclear"] == "await"     # human in the loop: a person decides unclear records
        assert "rob_domains" not in c["topic"] and "rob_tool_name" not in c["topic"]   # drafted with the protocol
        res3 = lib.new_topic({"key": "rob_t", "question": "Q?", "seed_eligibility": "Include X.", "agent_model": "claude-haiku-5-5",
                              "rob_tool_name": "RoB 2", "rob_domains": "missing_outcome_data: Were outcomes available?"})
        c3 = load_config(tmp_path / res3["path"])
        assert c3["topic"]["rob_tool_name"] == "RoB 2" and c3["topic"]["rob_domains"] == [
            {"name": "missing_outcome_data", "description": "Were outcomes available?"}]
        res2 = lib.new_run({"topic_path": "configs/review/new_t/topic.yaml", "name": "ao", "agent_model": "claude-haiku-5-5",
                            "human_mode": "agent_only", "fulltext_unclear": "exclude"})
        assert load_config(tmp_path / res2["path"])["pipeline"]["fulltext_unclear"] == "exclude"
    finally:
        os.chdir(cwd)
