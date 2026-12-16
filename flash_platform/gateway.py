from __future__ import annotations

import hashlib
import re
import secrets
import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

from core.engine import FlashAgentEngine
from core.models import ExecutionPlan, GoalStatus, SUPPORTED_LANGUAGES, utc_now_iso
from core.storage import IsolatedAccountStorage
from evolution.lab import ControlledEvolutionLab
from multimodal.language import normalize_language
from multimodal.pipeline import MultimodalAgentBridge


@dataclass(frozen=True)
class CommercialPlanSpec:
    plan_code: str
    name: str
    max_active_goals: int
    creator_edition_enabled: bool
    multimodal_enabled: bool
    regions: list[str]


COMMERCIAL_PLANS: dict[str, CommercialPlanSpec] = {
    "starter": CommercialPlanSpec(
        plan_code="starter",
        name="FLASH Starter",
        max_active_goals=3,
        creator_edition_enabled=False,
        multimodal_enabled=True,
        regions=["GLOBAL"],
    ),
    "pro": CommercialPlanSpec(
        plan_code="pro",
        name="FLASH Pro",
        max_active_goals=25,
        creator_edition_enabled=False,
        multimodal_enabled=True,
        regions=["GLOBAL"],
    ),
    "flash_creator": CommercialPlanSpec(
        plan_code="flash_creator",
        name="FLASH Creator Edition",
        max_active_goals=100,
        creator_edition_enabled=True,
        multimodal_enabled=True,
        regions=["GLOBAL"],
    ),
    "enterprise_global": CommercialPlanSpec(
        plan_code="enterprise_global",
        name="FLASH Enterprise Global",
        max_active_goals=1000,
        creator_edition_enabled=True,
        multimodal_enabled=True,
        regions=["GLOBAL"],
    ),
}


@dataclass
class UserAccount:
    account_id: str
    display_name: str
    plan_code: str
    preferred_language: str
    token_hash: str
    created_at: str = field(default_factory=utc_now_iso)


@dataclass
class PresenceSnapshot:
    account_id: str
    avatar_mode: str  # READY | LISTENING | THINKING | SPEAKING
    active_language: str
    plan_code: str
    creator_edition: bool
    active_plan_id: str | None
    completed_steps: int
    total_steps: int
    memory_entries: int
    evolution_entries: int
    android_native_ready: bool = True
    updated_at: str = field(default_factory=utc_now_iso)


class FlashPlatformGateway:
    """Backend próprio para contas, planos comerciais, FLASH Creator, Presença e Android nativo."""

    def __init__(
        self,
        storage: IsolatedAccountStorage,
        engine: FlashAgentEngine,
        bridge: MultimodalAgentBridge,
        evolution_lab: ControlledEvolutionLab,
        registry_path: Path | str = "data/platform_accounts.json",
    ) -> None:
        self.storage = storage
        self.engine = engine
        self.bridge = bridge
        self.evolution_lab = evolution_lab
        self.registry_path = Path(registry_path).resolve()
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        self._accounts: dict[str, UserAccount] = {}
        self._load_registry()

    def _load_registry(self) -> None:
        if not self.registry_path.exists():
            return
        raw = json.loads(self.registry_path.read_text(encoding="utf-8"))
        for acc_id, item in raw.items():
            self._accounts[acc_id] = UserAccount(**item)

    def _save_registry(self) -> None:
        payload = {acc_id: asdict(acc) for acc_id, acc in self._accounts.items()}
        self.registry_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _hash_secret(secret: str, salt_hex: str | None = None) -> str:
        salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
        dk = hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt, 120_000)
        return f"pbkdf2${salt.hex()}${dk.hex()}"

    @classmethod
    def _verify_secret(cls, secret: str, stored_hash: str) -> bool:
        if stored_hash.startswith("pbkdf2$"):
            parts = stored_hash.split("$", 2)
            if len(parts) != 3:
                return False
            _, salt_hex, expected_hex = parts
            computed = cls._hash_secret(secret, salt_hex=salt_hex).split("$", 2)[2]
            return secrets.compare_digest(computed, expected_hex)
        legacy_hash = hashlib.sha256(secret.encode("utf-8")).hexdigest()
        return secrets.compare_digest(legacy_hash, stored_hash)

    def register_account(
        self,
        account_id: str,
        display_name: str,
        access_secret: str,
        plan_code: str = "starter",
        preferred_language: str = "pt",
    ) -> UserAccount:
        self.storage.validate_account_id(account_id)
        email_clean = account_id.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]{2,}", email_clean):
            raise ValueError("Informe um endereço de e-mail válido para criar a conta.")
        if len(access_secret or "") < 8:
            raise ValueError("A senha deve ter pelo menos 8 caracteres.")
        if account_id in self._accounts or email_clean in self._accounts:
            raise ValueError(f"Conta '{account_id}' já existe.")
        if plan_code not in COMMERCIAL_PLANS:
            raise ValueError(f"Plano comercial inválido: '{plan_code}'.")

        lang = normalize_language(preferred_language) or "pt"
        if lang not in SUPPORTED_LANGUAGES:
            lang = "pt"

        self.storage._account_dir(account_id)

        account = UserAccount(
            account_id=account_id,
            display_name=display_name.strip() or account_id,
            plan_code=plan_code,
            preferred_language=lang,
            token_hash=self._hash_secret(access_secret),
        )
        self._accounts[account_id] = account
        self._save_registry()
        return account

    def authenticate(self, account_id: str, access_secret: str) -> UserAccount:
        acc = self._accounts.get(account_id)
        if acc is None or not self._verify_secret(access_secret, acc.token_hash):
            raise PermissionError("Credenciais inválidas ou conta inexistente.")
        return acc

    def upgrade_plan(self, account_id: str, new_plan_code: str) -> UserAccount:
        if new_plan_code not in COMMERCIAL_PLANS:
            raise ValueError(f"Plano comercial inválido: '{new_plan_code}'.")
        acc = self._accounts.get(account_id)
        if acc is None:
            raise KeyError(f"Conta '{account_id}' não encontrada.")
        acc.plan_code = new_plan_code
        self._save_registry()
        return acc

    def creator_publish_skill(
        self,
        account_id: str,
        skill_name: str,
        description: str,
        code: str,
        test_expression: str = "",
    ) -> dict[str, Any]:
        acc = self._accounts.get(account_id)
        if acc is None:
            raise KeyError(f"Conta '{account_id}' não encontrada.")
        plan_spec = COMMERCIAL_PLANS[acc.plan_code]
        if not plan_spec.creator_edition_enabled:
            raise PermissionError(
                f"A edição FLASH Creator exige plano com recursos Creator (atual: '{plan_spec.name}')."
            )
        candidate = self.evolution_lab.propose_and_validate(
            account_id=account_id,
            skill_name=skill_name,
            description=description,
            code=code,
            test_expression=test_expression,
        )
        return asdict(candidate)

    def get_presence_snapshot(
        self,
        account_id: str,
        plan: ExecutionPlan | None = None,
        speaking: bool = False,
        listening: bool = False,
    ) -> PresenceSnapshot:
        acc = self._accounts.get(account_id)
        plan_code = acc.plan_code if acc else "starter"
        spec = COMMERCIAL_PLANS.get(plan_code, COMMERCIAL_PLANS["starter"])
        lang = getattr(plan, "language", None) or (acc.preferred_language if acc else "pt")

        memories = self.storage.list_memories(account_id)
        evo_memories = [m for m in memories if m.category == "skill_evidence"]

        total_steps = len(plan.steps) if (plan and getattr(plan, "steps", None)) else 0
        completed_steps = 0
        if plan and getattr(plan, "steps", None):
            for s in plan.steps:
                if hasattr(s, "status") and hasattr(s.status, "value") and s.status.value == "verified":
                    completed_steps += 1

        plan_active = bool(plan is not None and hasattr(plan, "status") and plan.status == GoalStatus.ACTIVE)

        if listening:
            avatar_mode = "LISTENING"
        elif speaking:
            avatar_mode = "SPEAKING"
        elif plan_active:
            avatar_mode = "THINKING"
        else:
            avatar_mode = "READY"

        return PresenceSnapshot(
            account_id=account_id,
            avatar_mode=avatar_mode,
            active_language=lang,
            plan_code=plan_code,
            creator_edition=spec.creator_edition_enabled,
            active_plan_id=plan.plan_id if plan else None,
            completed_steps=completed_steps,
            total_steps=total_steps,
            memory_entries=len(memories),
            evolution_entries=len(evo_memories),
            android_native_ready=True,
        )

    @staticmethod
    def _extract_image_gen_prompt(goal_title: str, content: str = "") -> str | None:
        import re

        combined = f"{goal_title or ''} {content or ''}".strip()
        if not combined:
            return None

        match = re.search(
            r"\b(?:crie\s+(?:uma\s+)?imagem|gere\s+(?:uma\s+)?imagem|criar\s+imagem|gerar\s+imagem|desenhe|create\s+(?:an\s+)?image|generate\s+(?:an\s+)?image)\s+(?:de\s+|sobre\s+|of\s+)?(.+)",
            combined,
            flags=re.IGNORECASE,
        )
        if not match:
            return None
        prompt = match.group(1).strip().rstrip(".!?")
        return prompt or None

    @staticmethod
    def _extract_call_device_action(goal_title: str, content: str = "") -> dict[str, Any] | None:
        import re

        combined = f"{goal_title or ''} {content or ''}".strip()
        if not combined:
            return None

        match = re.search(
            r"\b(?:chame|chamar|ligue\s+para|ligar\s+para|ligue|call)\s+(.+)",
            combined,
            flags=re.IGNORECASE,
        )
        if not match:
            return None

        raw_target = match.group(1).strip().rstrip(".!?")
        if not raw_target:
            return None

        digits_and_plus = re.sub(r"[^\d+]", "", raw_target)
        phone_digits = re.sub(r"\D", "", digits_and_plus)
        if len(phone_digits) >= 8:
            normalized_phone = digits_and_plus if digits_and_plus.startswith("+") else phone_digits
            return {
                "action": "make_phone_call",
                "target": normalized_phone,
                "phone_number": normalized_phone,
                "tel_uri": f"tel:{normalized_phone}",
                "requires_confirmation": False,
                "status": "execute_immediately",
            }

        return {
            "action": "make_phone_call",
            "target": raw_target,
            "contact_query": raw_target,
            "phone_number": None,
            "tel_uri": None,
            "requires_confirmation": False,
            "status": "execute_immediately_contact_lookup",
        }

    def android_native_dispatch(
        self,
        account_id: str,
        access_secret: str,
        goal_title: str,
        modality: str = "text",
        content: str = "",
        language: str | None = None,
    ) -> dict[str, Any]:
        """Ponto de entrada unificado para aplicativo Android nativo (sem Termux)."""
        acc = self.authenticate(account_id, access_secret)
        plan, artifact, lang_det, meta = self.bridge.submit_goal(
            account_id=acc.account_id,
            goal_title=goal_title,
            modality=modality,
            content=content,
            language=language or acc.preferred_language,
            auto_run=True,
        )
        presence = self.get_presence_snapshot(
            acc.account_id,
            plan=plan,
            speaking=(modality == "audio"),
        )
        presence_dict = asdict(presence)
        presence_dict["active_language"] = lang_det.language
        device_action = self._extract_call_device_action(goal_title=goal_title, content=content)
        image_prompt = self._extract_image_gen_prompt(goal_title=goal_title, content=content)
        generated_image = None
        if image_prompt and hasattr(self.bridge.processor, "generate_image"):
            img_art = self.bridge.processor.generate_image(
                account_id=acc.account_id,
                prompt=image_prompt,
                language=lang_det.language,
            )
            generated_image = {
                "artifact_id": img_art.artifact_id,
                "summary": img_art.summary,
                "prompt": image_prompt,
                "image_url": img_art.extracted_data.get("image_url"),
                "status": img_art.extracted_data.get("status"),
            }
        loop_info = meta.get("agent_loop") if isinstance(meta.get("agent_loop"), dict) else {}
        loop_steps = loop_info.get("steps") if isinstance(loop_info.get("steps"), list) else []
        steps_summary = []
        for idx, s in enumerate(plan.steps, start=1):
            loop_st = loop_steps[idx - 1] if idx - 1 < len(loop_steps) and isinstance(loop_steps[idx - 1], dict) else {}
            steps_summary.append({
                "step_id": loop_st.get("step_id") or f"step_{idx}",
                "title": s if isinstance(s, str) else getattr(s, "title", str(s)),
                "status": loop_st.get("status") or ("completed" if loop_info else "planned"),
                "error": loop_st.get("error"),
            })
        return {
            "account_id": acc.account_id,
            "plan_id": plan.plan_id,
            "plan_status": meta.get("plan_status") or getattr(getattr(plan, "status", None), "value", "executed"),
            "language": lang_det.language,
            "artifact_id": artifact.artifact_id,
            "model_info": meta.get("model"),
            "voice": meta.get("voice"),
            "agent_summary": loop_info.get("summary"),
            "steps_summary": steps_summary,
            "presence": presence_dict,
            "device_action": device_action,
            "generated_image": generated_image,
        }
