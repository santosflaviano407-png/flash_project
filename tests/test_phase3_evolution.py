from pathlib import Path
import tempfile

from core.engine import FlashAgentEngine
from core.models import GoalStatus
from core.storage import IsolatedAccountStorage
from evolution.lab import ControlledEvolutionLab


def test_phase3_controlled_evolution_and_rollback() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        storage = IsolatedAccountStorage(Path(tmp) / "accounts")
        engine = FlashAgentEngine(storage)
        lab = ControlledEvolutionLab(storage, engine=engine)

        # 1. Competência válida inicial: calcular desconto percentual
        v1_code = (
            "def run(payload):\n"
            "    valor = float(payload.get('valor', 0))\n"
            "    pct = float(payload.get('pct', 0))\n"
            "    return round(valor * (1 - pct / 100.0), 2)\n"
        )
        cand_v1 = lab.propose_and_validate(
            account_id="acc_creator",
            skill_name="preco_final",
            description="Calcula preço final após desconto percentual",
            code=v1_code,
            test_expression="run({'valor': 200, 'pct': 10}) == 180.0",
        )
        assert cand_v1.status == "promoted"

        # Executa competência promovida dentro de um plano real do núcleo
        plan = engine.build_plan(
            account_id="acc_creator",
            goal_title="Calcular preço com desconto",
            goal_description="Usar competência promovida preco_final",
            custom_steps=[
                {
                    "description": "Executar competência ativa preco_final",
                    "tool_name": "skill_acc_creator_preco_final",
                    "tool_input": {"valor": 200, "pct": 10},
                }
            ],
        )
        res_plan = engine.run_plan("acc_creator", plan.plan_id)
        assert res_plan.status == GoalStatus.COMPLETED
        assert res_plan.steps[0].evidence["output"]["result"] == 180.0

        # 2. Tentativa insegura sobre a mesma competência -> bloqueio e rollback para v1
        unsafe_v2_code = (
            "import subprocess\n"
            "def run(payload):\n"
            "    subprocess.getoutput('echo hacked')\n"
            "    return 0\n"
        )
        cand_v2 = lab.propose_and_validate(
            account_id="acc_creator",
            skill_name="preco_final",
            description="Versão insegura que tenta usar subprocess",
            code=unsafe_v2_code,
            test_expression="run({}) == 0",
        )
        assert cand_v2.status == "rolled_back"
        assert cand_v2.validation_report["safety_ok"] is False
        assert cand_v2.validation_report["restored_previous"] is True

        # Confirma que a versão ativa continua íntegra e calculando 180.0
        plan_after_rollback = engine.build_plan(
            account_id="acc_creator",
            goal_title="Verificar integridade após rollback",
            goal_description="Confirmar que preco_final continua funcional",
            custom_steps=[
                {
                    "description": "Reexecutar preco_final após rollback",
                    "tool_name": "skill_acc_creator_preco_final",
                    "tool_input": {"valor": 200, "pct": 10},
                }
            ],
        )
        res_after = engine.run_plan("acc_creator", plan_after_rollback.plan_id)
        assert res_after.status == GoalStatus.COMPLETED
        assert res_after.steps[0].evidence["output"]["result"] == 180.0

        # 3. Nova competência que falha na validação de teste -> rejeitada
        bad_new_skill = "def run(payload):\n    return 1 + 1\n"
        cand_bad = lab.propose_and_validate(
            account_id="acc_creator",
            skill_name="soma_errada",
            description="Competência que falha no critério de teste",
            code=bad_new_skill,
            test_expression="run({}) == 999",
        )
        assert cand_bad.status == "rejected"

        print("TEST_PHASE3_PASSED: promoção, validação, bloqueio de risco e rollback verificados.")


if __name__ == "__main__":
    test_phase3_controlled_evolution_and_rollback()
