from __future__ import annotations

import json
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any

from core.models import ExecutionPlan, MemoryRecord, PlanStep, StepStatus, GoalStatus

_ACCOUNT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,64}$")


class AccountStorageError(ValueError):
    pass


class IsolatedAccountStorage:
    """Armazenamento estritamente isolado por account_id."""

    def __init__(self, root_dir: Path | str = "data/accounts") -> None:
        self.root_dir = Path(root_dir).resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def validate_account_id(account_id: str) -> str:
        if not isinstance(account_id, str) or not _ACCOUNT_ID_RE.match(account_id):
            raise AccountStorageError(
                "account_id inválido: use apenas letras, números, '-' ou '_' (3 a 64 caracteres)."
            )
        return account_id

    def _account_dir(self, account_id: str) -> Path:
        valid_id = self.validate_account_id(account_id)
        target = (self.root_dir / valid_id).resolve()
        if self.root_dir not in target.parents:
            raise AccountStorageError("Caminho de conta fora do diretório permitido.")
        (target / "plans").mkdir(parents=True, exist_ok=True)
        (target / "evidence").mkdir(parents=True, exist_ok=True)
        return target


    @staticmethod
    def _assert_safe_payload(value: object) -> None:
        text = str(value).lower()
        forbidden = (
            "delete_personal",
            "wipe_user_data",
            "rm -rf",
            "shutil.rmtree",
            "os.remove",
            "unlink(",
            "drop table",
            "export_secrets",
            "dump_credentials",
            "expose_private",
            "send_personal_data",
        )
        if any(tok in text for tok in forbidden):
            raise PermissionError("Bloqueado: o FLASH nunca apaga nem expõe dados pessoais.")

    def save_memory(self, record: MemoryRecord) -> Path:
        acc_dir = self._account_dir(record.account_id)
        mem_path = acc_dir / "memory.jsonl"
        line = json.dumps(asdict(record), ensure_ascii=False) + "\n"
        with mem_path.open("a", encoding="utf-8") as f:
            f.write(line)
        return mem_path

    def list_memories(self, account_id: str, category: str | None = None) -> list[MemoryRecord]:
        acc_dir = self._account_dir(account_id)
        mem_path = acc_dir / "memory.jsonl"
        if not mem_path.exists():
            return []
        items: list[MemoryRecord] = []
        with mem_path.open("r", encoding="utf-8") as f:
            for raw in f:
                raw = raw.strip()
                if not raw:
                    continue
                data = json.loads(raw)
                if data.get("account_id") != account_id:
                    continue
                if category and data.get("category") != category:
                    continue
                items.append(MemoryRecord(**data))
        return items

    def save_plan(self, plan: ExecutionPlan) -> Path:
        acc_dir = self._account_dir(plan.account_id)
        plan_path = acc_dir / "plans" / f"{plan.plan_id}.json"
        payload = asdict(plan)
        payload["status"] = plan.status.value
        for step in payload["steps"]:
            step["status"] = step["status"].value if isinstance(step["status"], StepStatus) else step["status"]
        plan_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return plan_path

    def load_plan(self, account_id: str, plan_id: str) -> ExecutionPlan:
        acc_dir = self._account_dir(account_id)
        safe_id = Path(plan_id).name
        plan_path = acc_dir / "plans" / f"{safe_id}.json"
        if not plan_path.exists():
            raise FileNotFoundError(f"Plano '{safe_id}' não encontrado para a conta '{account_id}'.")
        data = json.loads(plan_path.read_text(encoding="utf-8"))
        if data.get("account_id") != account_id:
            raise AccountStorageError("Violação de isolamento: plano pertence a outra conta.")
        steps = [
            PlanStep(
                step_id=s["step_id"],
                description=s["description"],
                tool_name=s["tool_name"],
                tool_input=s.get("tool_input", {}),
                status=StepStatus(s["status"]),
                attempts=s.get("attempts", 0),
                max_attempts=s.get("max_attempts", 2),
                evidence=s.get("evidence", {}),
                error=s.get("error"),
            )
            for s in data.get("steps", [])
        ]
        return ExecutionPlan(
            plan_id=data["plan_id"],
            account_id=data["account_id"],
            goal_title=data["goal_title"],
            goal_description=data["goal_description"],
            language=data.get("language", "pt"),
            steps=steps,
            status=GoalStatus(data.get("status", GoalStatus.ACTIVE.value)),
            created_at=data.get("created_at", ""),
            updated_at=data.get("updated_at", ""),
        )

    def record_evidence(self, account_id: str, plan_id: str, step_id: str, payload: dict[str, Any]) -> Path:
        acc_dir = self._account_dir(account_id)
        ev_path = acc_dir / "evidence" / f"{plan_id}_{step_id}.json"
        ev_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return ev_path
