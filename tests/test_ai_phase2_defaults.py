"""Phase 2 defaults: licence-safe model, short unload time, small model context. Pure constants, no server."""
from app import ai_agent, ai_assistant, ai_local_config as cfg


def test_default_model_is_not_the_research_licence_one():
    assert cfg.DEFAULT_MODEL == "qwen3:4b-instruct-2507-q4_K_M"
    assert not cfg.DEFAULT_MODEL.startswith("qwen2.5:3b")
    assert cfg.resolve_model({}, "/nonexistent/.env") == cfg.DEFAULT_MODEL
    assert cfg.resolve_model({"LOCAL_AI_MODEL": "x-cloud"}, "/nonexistent/.env") == cfg.DEFAULT_MODEL


def test_model_unloads_after_three_minutes_and_generation_has_a_60s_limit():
    assert ai_assistant.KEEP_ALIVE == "3m"
    assert ai_assistant.GENERATION_TIMEOUT_SECONDS == 60.0


def test_model_context_row_limits():
    assert (ai_agent.PLAN_EMPLOYEE_CAP, ai_agent.PLAN_MATCH_CAP, ai_agent.PLAN_RECORD_CAP) == (12, 12, 6)
