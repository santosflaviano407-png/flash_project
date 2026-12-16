from pathlib import Path
import tempfile

from core.engine import FlashAgentEngine
from core.storage import IsolatedAccountStorage
from evolution.lab import ControlledEvolutionLab
from multimodal.pipeline import MultimodalAgentBridge, MultimodalProcessor
from flash_platform.gateway import FlashPlatformGateway


def test_phase4_accounts_creator_presence_and_android_gateway() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        storage = IsolatedAccountStorage(tmp_path / "accounts")
        engine = FlashAgentEngine(storage)
        processor = MultimodalProcessor(storage)
        bridge = MultimodalAgentBridge(engine, processor)
        evo_lab = ControlledEvolutionLab(storage, engine=engine)
        gateway = FlashPlatformGateway(
            storage=storage,
            engine=engine,
            bridge=bridge,
            evolution_lab=evo_lab,
            registry_path=tmp_path / "platform_accounts.json",
        )

        # 1. Registo de conta Starter e bloqueio da edição FLASH Creator antes do upgrade
        gateway.register_account(
            account_id="acc_creator_01",
            display_name="Criador Santiago",
            access_secret="segredo_forte_123",
            plan_code="starter",
            preferred_language="kea",
        )

        blocked = False
        try:
            gateway.creator_publish_skill(
                account_id="acc_creator_01",
                skill_name="saudacao_kea",
                description="Saudação em Kriolu",
                code="def run(payload):\n    return 'Bon dia, nha amigu!'\n",
                test_expression="run({}) == 'Bon dia, nha amigu!'",
            )
        except PermissionError:
            blocked = True
        assert blocked is True

        # 2. Upgrade para FLASH Creator Edition e publicação validada
        gateway.upgrade_plan("acc_creator_01", "flash_creator")
        pub_result = gateway.creator_publish_skill(
            account_id="acc_creator_01",
            skill_name="saudacao_kea",
            description="Saudação em Kriolu",
            code="def run(payload):\n    return 'Bon dia, nha amigu!'\n",
            test_expression="run({}) == 'Bon dia, nha amigu!'",
        )
        assert pub_result["status"] == "promoted"

        # 3. Fluxo de cliente Android nativo (sem Termux) + estado de presença
        dispatch = gateway.android_native_dispatch(
            account_id="acc_creator_01",
            access_secret="segredo_forte_123",
            goal_title="Executar fluxo nativo em Kriolu",
            modality="text",
            content="Bon dia FLASH, nha projetu sta na kaminhu dretu.",
        )
        assert dispatch["plan_status"] == "completed"
        assert dispatch["language"] == "kea"
        assert dispatch["presence"]["avatar_mode"] == "verified"
        assert dispatch["presence"]["creator_edition"] is True
        assert dispatch["presence"]["android_native_ready"] is True
        assert dispatch["presence"]["evolution_entries"] == 1

        print("TEST_PHASE4_PASSED: contas, planos, FLASH Creator, presença e gateway Android verificados.")


if __name__ == "__main__":
    test_phase4_accounts_creator_presence_and_android_gateway()
