from pathlib import Path
import tempfile

from core.engine import FlashAgentEngine
from core.models import GoalStatus, StepStatus
from core.storage import IsolatedAccountStorage


def test_phase1_execution_continuity_and_isolation() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        storage = IsolatedAccountStorage(Path(tmp) / "accounts")
        engine = FlashAgentEngine(storage)

        attempts_counter = {"count": 0}

        def flaky_diagnostic_tool(account_id: str, payload: dict) -> dict:
            attempts_counter["count"] += 1
            if attempts_counter["count"] == 1:
                raise RuntimeError("Falha transitória simulada na primeira tentativa")
            return {"account": account_id, "checked_items": len(payload.get("items", [])), "healthy": True}

        engine.register_tool("diagnostic", flaky_diagnostic_tool)

        plan = engine.build_plan(
            account_id="acc_alpha",
            goal_title="Auditoria inicial do ambiente",
            goal_description="Verificar estado inicial e registar contexto",
            language="kea",
            custom_steps=[
                {
                    "description": "Guardar contexto inicial",
                    "tool_name": "remember",
                    "tool_input": {"category": "context", "content": "Projeto FLASH iniciado em kea."},
                },
                {
                    "description": "Executar diagnóstico com recuperação automática",
                    "tool_name": "diagnostic",
                    "tool_input": {"items": ["runtime", "storage", "isolation"]},
                    "max_attempts": 2,
                },
            ],
        )

        finished = engine.run_plan("acc_alpha", plan.plan_id)
        assert finished.status == GoalStatus.COMPLETED
        assert all(s.status == StepStatus.VERIFIED for s in finished.steps)
        assert attempts_counter["count"] == 2

        re_run = engine.run_plan("acc_alpha", plan.plan_id)
        assert re_run.status == GoalStatus.COMPLETED
        assert attempts_counter["count"] == 2

        alpha_memories = storage.list_memories("acc_alpha")
        beta_memories = storage.list_memories("acc_beta")
        assert len(alpha_memories) == 1
        assert len(beta_memories) == 0

        print("TEST_PHASE1_PASSED: execução, continuidade e isolamento verificados com evidência.")


if __name__ == "__main__":
    test_phase1_execution_continuity_and_isolation()
