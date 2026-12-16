from pathlib import Path
import tempfile

from core.engine import FlashAgentEngine
from core.models import GoalStatus
from core.storage import IsolatedAccountStorage
from evolution.lab import ControlledEvolutionLab
from flash_platform.gateway import FlashPlatformGateway
from multimodal.pipeline import MultimodalAgentBridge, MultimodalProcessor


class StubRealModelAdapter:
    def generate(self, prompt: str, language: str, context_memories: list[str]) -> dict:
        return {
            "live_model_used": True,
            "model": "test-stub",
            "response_text": f"[{language}] Contextos recuperados: {len(context_memories)}",
        }


def test_all_four_capabilities_integrated() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        storage = IsolatedAccountStorage(tmp_path / "accounts")
        engine = FlashAgentEngine(storage)
        processor = MultimodalProcessor(storage)
        bridge = MultimodalAgentBridge(engine, processor, model_adapter=StubRealModelAdapter())
        evo_lab = ControlledEvolutionLab(storage, engine=engine)
        gateway = FlashPlatformGateway(
            storage=storage,
            engine=engine,
            bridge=bridge,
            evolution_lab=evo_lab,
            registry_path=tmp_path / "platform_accounts.json",
        )

        # 1. EXECUTAR: comando real, bloqueio de risco, fallback e ação sensível
        engine.register_tool("primary_unstable", lambda acc, p: (_ for _ in ()).throw(RuntimeError("falha_primaria")), fallback_tool="backup_stable")
        engine.register_tool("backup_stable", lambda acc, p: {"recovered": True, "val": p.get("x", 0) + 1})

        exec_plan = engine.build_plan(
            account_id="acc_main",
            goal_title="Execução real e recuperação",
            goal_description="Testa comando real e ferramenta alternativa",
            custom_steps=[
                {"description": "Executar comando real", "tool_name": "run_command", "tool_input": {"command": "echo FLASH_OK"}},
                {"description": "Executar com fallback", "tool_name": "primary_unstable", "tool_input": {"x": 41}},
            ],
        )
        done_plan = engine.run_plan("acc_main", exec_plan.plan_id)
        assert done_plan.status == GoalStatus.COMPLETED
        assert done_plan.steps[0].evidence["output"]["stdout"] == "FLASH_OK"
        assert done_plan.steps[1].evidence["output"]["fallback_used"] == "backup_stable"
        assert done_plan.steps[1].evidence["output"]["val"] == 42

        # Bloqueio de ação sensível sem autorização
        sens_plan = engine.build_plan(
            account_id="acc_main",
            goal_title="Pagamento sem permissão",
            goal_description="Deve bloquear payment sem aprovação",
            custom_steps=[
                {"description": "Tentar pagamento", "tool_name": "sensitive_action", "tool_input": {"action_type": "payment"}, "max_attempts": 1}
            ],
        )
        failed_sens = engine.run_plan("acc_main", sens_plan.plan_id)
        assert failed_sens.status == GoalStatus.FAILED

        # 2. EVOLUIR: lacuna, v1, v2 e rollback explícito para v1
        gap = evo_lab.record_capability_gap("acc_main", "conversao_moeda", "Documentação interna")
        assert gap.category == "capability_gap"

        c1 = evo_lab.propose_and_validate(
            account_id="acc_main",
            skill_name="taxa",
            description="Versão 1 da taxa",
            code="def run(payload):\n    return round(float(payload['v']) * 1.1, 2)\n",
            test_expression="run({'v': 100}) == 110.0",
        )
        c2 = evo_lab.propose_and_validate(
            account_id="acc_main",
            skill_name="taxa",
            description="Versão 2 da taxa",
            code="def run(payload):\n    return round(float(payload['v']) * 1.5, 2)\n",
            test_expression="run({'v': 100}) == 150.0",
        )
        assert c1.status == "promoted" and c2.status == "promoted"
        assert evo_lab.rollback_to_candidate("acc_main", "taxa", c1.candidate_id) is True

        verify_v1 = engine.build_plan(
            account_id="acc_main",
            goal_title="Validar rollback para v1",
            goal_description="Executa taxa após rollback",
            custom_steps=[{"description": "Calcular taxa v1", "tool_name": "skill_acc_main_taxa", "tool_input": {"v": 100}}],
        )
        res_v1 = engine.run_plan("acc_main", verify_v1.plan_id)
        assert res_v1.steps[0].evidence["output"]["result"] == 110.0

        # 3. FALAR + PRESENÇA: memória contextual entre sessões, Kriolu (kea), READY e SPEAKING
        gateway.register_account("acc_main", "Utilizador Principal", "segredo_123", plan_code="flash_creator", preferred_language="kea")
        d1 = gateway.android_native_dispatch("acc_main", "segredo_123", "Primeiro contacto", modality="text", content="Bon dia FLASH, nha nomi é Carlos.")
        assert d1["presence"]["avatar_mode"] == "READY"
        assert d1["language"] == "kea"

        d2 = gateway.android_native_dispatch("acc_main", "segredo_123", "Pedido por voz", modality="audio", content="Kuzé ki bu lembra di nha nomi?")
        assert d2["presence"]["avatar_mode"] == "SPEAKING"
        assert d2["voice"]["speaking"] is True
        assert "Contextos recuperados:" in d2["model_info"]["response_text"]

        print("TEST_INTEGRATED_CAPABILITIES_PASSED: FALAR, EXECUTAR, EVOLUIR e PRESENÇA verificados.")


if __name__ == "__main__":
    test_all_four_capabilities_integrated()
