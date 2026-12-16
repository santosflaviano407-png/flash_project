from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

from core.models import utc_now_iso
from core.storage import IsolatedAccountStorage


SUPPORTED_LANGUAGES = ("pt", "en", "es", "fr")


@dataclass
class AccountProfile:
    account_id: str
    display_name: str
    language: str = "pt"
    timezone: str = "UTC"
    onboarding_completed: bool = True
    updated_at: str = field(default_factory=utc_now_iso)


class OnboardingManager:
    """Gerencia cadastro de conta, idioma preferido e saudação proativa ao voltar."""

    def __init__(self, storage: IsolatedAccountStorage) -> None:
        self.storage = storage

    def _profile_path(self, account_id: str) -> Path:
        self.storage.validate_account_id(account_id)
        out = self.storage._account_dir(account_id) / "profile"
        out.mkdir(parents=True, exist_ok=True)
        return out / "profile.json"

    def configure_account(
        self,
        account_id: str,
        display_name: str = "Usuário FLASH",
        language: str = "pt",
        timezone: str = "UTC",
    ) -> dict[str, Any]:
        lang = language.strip().lower()
        if lang not in SUPPORTED_LANGUAGES:
            lang = "pt"
        clean_name = display_name.strip()[:80] or "Usuário FLASH"
        prof = AccountProfile(
            account_id=account_id,
            display_name=clean_name,
            language=lang,
            timezone=timezone.strip() or "UTC",
            onboarding_completed=True,
        )
        self._profile_path(account_id).write_text(
            json.dumps(asdict(prof), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return asdict(prof)

    def get_profile(self, account_id: str) -> dict[str, Any]:
        path = self._profile_path(account_id)
        if not path.exists():
            return asdict(AccountProfile(account_id=account_id, display_name=account_id, language="pt"))
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            lang = str(data.get("language") or "pt").lower()
            if lang not in SUPPORTED_LANGUAGES:
                lang = "pt"
            return {
                "account_id": account_id,
                "display_name": str(data.get("display_name") or account_id),
                "language": lang,
                "timezone": str(data.get("timezone") or "UTC"),
                "onboarding_completed": bool(data.get("onboarding_completed", True)),
                "updated_at": str(data.get("updated_at") or utc_now_iso()),
            }
        except json.JSONDecodeError:
            return asdict(AccountProfile(account_id=account_id, display_name=account_id, language="pt"))

    def build_return_greeting(self, account_id: str, finding: str, missing: str, pending_count: int) -> str:
        prof = self.get_profile(account_id)
        name = prof["display_name"]
        lang = prof["language"]

        if lang == "en":
            return (
                f"Welcome back, {name}. While you were away, I checked your system. "
                f"What I found: {finding}. What still needs improvement: {missing}. "
                f"I have {pending_count} proposal(s) waiting for your approval."
            )
        if lang == "es":
            return (
                f"Bienvenido de nuevo, {name}. Mientras estabas fuera, revisé tu sistema. "
                f"Lo que encontré: {finding}. Lo que falta mejorar: {missing}. "
                f"Tengo {pending_count} propuesta(s) esperando tu aprobación."
            )
        if lang == "fr":
            return (
                f"Bon retour, {name}. Pendant votre absence, j'ai inspecté votre système. "
                f"Ce que j'ai trouvé : {finding}. Ce qu'il reste à améliorer : {missing}. "
                f"J'ai {pending_count} proposition(s) en attente de votre validation."
            )
        return (
            f"Bem-vindo de volta, {name}. Enquanto você estava fora, verifiquei o sistema. "
            f"O que encontrei: {finding}. O que está faltando para melhorar: {missing}. "
            f"Tenho {pending_count} proposta(s) aguardando o seu 'aprovo'."
        )
