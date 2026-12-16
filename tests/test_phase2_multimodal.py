from pathlib import Path
import tempfile

from core.engine import FlashAgentEngine
from core.models import GoalStatus
from core.storage import IsolatedAccountStorage
from multimodal.language import detect_language
from multimodal.pipeline import MultimodalAgentBridge, MultimodalProcessor


def test_phase2_multimodal_and_languages() -> None:
    assert detect_language("Bon dia, nha amigu sta dretu ku projetu FLASH?").language == "kea"
    assert detect_language("Olá, preciso analisar este documento e criar um plano.").language == "pt"
    assert detect_language("Bonjour, j'ai besoin d'analyser ce code et ce fichier.").language == "fr"
    assert detect_language("Hello, please inspect this code and create a plan.").language == "en"

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        storage = IsolatedAccountStorage(tmp_path / "accounts")
        engine = FlashAgentEngine(storage)
        processor = MultimodalProcessor(storage)
        bridge = MultimodalAgentBridge(engine, processor)

        doc_file = tmp_path / "notas.txt"
        doc_file.write_text("Relatório inicial do sistema FLASH em modo local.", encoding="utf-8")

        sample_code = "def somar(a: int, b: int) -> int:\n    return a + b\n"
        plan_kea, art_code, lang_kea = bridge.submit_goal(
            account_id="acc_santiago",
            goal_title="Analisar função em Kriolu",
            modality="code",
            content=sample_code,
            transcript_or_caption="Nha amigu, odja si es kodigu sta dretu",
            auto_run=True,
        )
        assert lang_kea.language == "kea"
        assert plan_kea.status == GoalStatus.COMPLETED
        assert art_code.extracted_data["syntax_ok"] is True
        assert "somar" in art_code.extracted_data["functions"]

        art_doc, _ = processor.process_input("acc_santiago", "document", file_path=doc_file, language="pt")
        art_aud, _ = processor.process_input("acc_santiago", "audio", transcript_or_caption="Bonjour, vérifie le système", language="fr")
        art_img, _ = processor.process_input("acc_santiago", "image", transcript_or_caption="Diagram of agent architecture", language="en")
        art_vid, _ = processor.process_input("acc_santiago", "video", transcript_or_caption="Demonstração de execução no Android", language="pt")

        assert art_doc.extracted_data["file"]["exists"] is True
        assert art_aud.extracted_data["voice_ready"] is True
        assert art_img.modality == "image"
        assert art_vid.modality == "video"

        mems = storage.list_memories("acc_santiago", category="multimodal")
        assert len(mems) == 6, f"Esperado 6 memórias 'multimodal', obtido {len(mems)}: {[m.content for m in mems]}"
        assert len(storage.list_memories("acc_outra")) == 0

        print("TEST_PHASE2_PASSED: PT, FR, EN, Kriolu (kea), modalidades e isolamento verificados.")


if __name__ == "__main__":
    test_phase2_multimodal_and_languages()
