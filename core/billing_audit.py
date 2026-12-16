from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

from core.models import make_id, utc_now_iso
from core.storage import IsolatedAccountStorage


PLAN_LIMITS: dict[str, dict[str, int]] = {
    "starter": {"max_agent_runs_per_day": 50, "max_proposals_per_day": 25},
    "pro": {"max_agent_runs_per_day": 500, "max_proposals_per_day": 200},
    "enterprise_global": {"max_agent_runs_per_day": 10000, "max_proposals_per_day": 5000},
}


@dataclass
class AuditEvent:
    event_id: str
    account_id: str
    plan_tier: str
    event_type: str
    summary: str
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=utc_now_iso)


class CommercialGuard:
    """Gerencia plano da conta, limites diários e log de auditoria sem vazar segredos."""

    def __init__(self, storage: IsolatedAccountStorage) -> None:
        self.storage = storage

    def _commercial_dir(self, account_id: str) -> Path:
        self.storage.validate_account_id(account_id)
        out = self.storage._account_dir(account_id) / "commercial"
        out.mkdir(parents=True, exist_ok=True)
        return out

    def _plan_path(self, account_id: str) -> Path:
        return self._commercial_dir(account_id) / "plan.json"

    def _audit_path(self, account_id: str) -> Path:
        return self._commercial_dir(account_id) / "audit_log.jsonl"

    def set_plan(self, account_id: str, tier: str) -> dict[str, Any]:
        normalized = tier.strip().lower()
        if normalized not in PLAN_LIMITS:
            raise ValueError(f"Plano inválido: {tier}. Use: {', '.join(PLAN_LIMITS)}")
        payload = {"account_id": account_id, "tier": normalized, "updated_at": utc_now_iso()}
        self._plan_path(account_id).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        self.record_event(account_id, "plan_updated", f"Plano definido para {normalized}")
        return payload

    def get_plan_tier(self, account_id: str) -> str:
        path = self._plan_path(account_id)
        if not path.exists():
            return "pro"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            tier = str(data.get("tier") or "pro").lower()
            return tier if tier in PLAN_LIMITS else "pro"
        except json.JSONDecodeError:
            return "pro"

    def record_event(
        self,
        account_id: str,
        event_type: str,
        summary: str,
        metadata: dict[str, Any] | None = None,
    ) -> AuditEvent:
        tier = self.get_plan_tier(account_id)
        ev = AuditEvent(
            event_id=make_id("aud"),
            account_id=account_id,
            plan_tier=tier,
            event_type=event_type,
            summary=summary,
            metadata=metadata or {},
        )
        with self._audit_path(account_id).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(ev), ensure_ascii=False) + "\n")
        return ev

    def check_and_consume_quota(self, account_id: str, metric: str = "max_agent_runs_per_day") -> dict[str, Any]:
        tier = self.get_plan_tier(account_id)
        limit = PLAN_LIMITS[tier][metric]
        today = utc_now_iso()[:10]
        event_target = "agent_execution" if metric == "max_agent_runs_per_day" else "proposal_created"

        used_today = 0
        audit_file = self._audit_path(account_id)
        if audit_file.exists():
            for line in audit_file.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if row.get("event_type") == event_target and str(row.get("created_at", "")).startswith(today):
                    used_today += 1

        if used_today >= limit:
            self.record_event(account_id, "quota_exceeded", f"Limite {metric} atingido ({used_today}/{limit})")
            raise RuntimeError(f"Limite diário do plano '{tier}' atingido ({used_today}/{limit}).")

        self.record_event(account_id, event_target, f"Consumo registrado para {metric} ({used_today + 1}/{limit})")
        return {"tier": tier, "used_today": used_today + 1, "limit": limit}

    def list_audit_events(self, account_id: str, limit: int = 20) -> list[dict[str, Any]]:
        audit_file = self._audit_path(account_id)
        if not audit_file.exists():
            return []
        rows: list[dict[str, Any]] = []
        for line in audit_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
        return rows[-limit:]
