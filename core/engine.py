from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Callable

from core.models import MemoryRecord, TaskPlan, make_id, utc_now_iso
from core.billing_audit import CommercialGuard
from core.storage import IsolatedAccountStorage


BLOCKED_AGENT_TOKENS = (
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


@dataclass
class AgentStepResult:
    step_id: str
    title: str
    status: str  # completed | blocked | pending_approval
    detail: str
    output: Any = None
    executed_at: str = field(default_factory=utc_now_iso)


class FlashAgentEngine:
    """Motor de agente autônomo: planeja, executa ferramentas seguras e protege dados pessoais."""

    def __init__(self, storage: IsolatedAccountStorage, guard: CommercialGuard | None = None) -> None:
        self.storage = storage
        self.guard = guard or CommercialGuard(storage)
        self._tools: dict[str, Callable[[str, dict[str, Any]], Any]] = {}
        self.register_default_tools()

    def register_tool(self, name: str, fn: Callable[[str, dict[str, Any]], Any]) -> None:
        self._tools[name] = fn

    def list_tools(self) -> list[str]:
        return sorted(self._tools.keys())

    def _is_forbidden_action(self, text: str) -> bool:
        low = text.lower()
        return any(tok in low for tok in BLOCKED_AGENT_TOKENS)

    def register_default_tools(self) -> None:
        def _inspect_account_state(account_id: str, _payload: dict[str, Any]) -> dict[str, Any]:
            memories = self.storage.list_memories(account_id)
            return {
                "account_id": account_id,
                "memory_count": len(memories),
                "latest_categories": [m.category for m in memories[-5:]],
            }

        def _save_agent_note(account_id: str, payload: dict[str, Any]) -> dict[str, Any]:
            content = str(payload.get("content") or "").strip()
            if not content:
                return {"saved": False, "reason": "empty_content"}
            if self._is_forbidden_action(content):
                return {"saved": False, "reason": "blocked_personal_data_policy"}
            rec = MemoryRecord(
                record_id=make_id("mem"),
                account_id=account_id,
                category=str(payload.get("category") or "agent_action"),
                content=content,
                metadata={"source": "flash_agent"},
            )
            self.storage.save_memory(rec)
            return {"saved": True, "record_id": rec.record_id}

        self.register_tool("inspect_account_state", _inspect_account_state)
        self.register_tool("save_agent_note", _save_agent_note)

    def build_plan(self, account_id: str, goal_title: str, content: str = "") -> TaskPlan:
        self.storage.validate_account_id(account_id)
        combined = f"{goal_title} {content}".strip()
        steps = [
            "1. Verificar estado atual da conta e contexto armazenado",
            "2. Validar regras de segurança (proibido apagar ou expor dados pessoais)",
            f"3. Executar ação para o objetivo: {goal_title}",
            "4. Registrar resultado auditável e preparar relatório na tela e por voz",
        ]
        return TaskPlan(
            plan_id=make_id("plan"),
            account_id=account_id,
            goal_title=goal_title,
            goal_description=combined or goal_title,
            steps=steps,
            requires_approval=self._is_forbidden_action(combined),
        )

    def run_agent_loop(
        self,
        account_id: str,
        goal_title: str,
        content: str = "",
        tool_name: str | None = None,
        tool_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.storage.validate_account_id(account_id)
        quota = self.guard.check_and_consume_quota(account_id, "max_agent_runs_per_day")
        plan = self.build_plan(account_id=account_id, goal_title=goal_title, content=content)
        results: list[AgentStepResult] = []

        # Passo 1: diagnóstico de estado real
        state_out = self._tools["inspect_account_state"](account_id, {})
        results.append(
            AgentStepResult(
                step_id=make_id("step"),
                title="Diagnóstico de estado",
                status="completed",
                detail="Estado da conta inspecionado sem alterações destrutivas.",
                output=state_out,
            )
        )

        # Passo 2: bloqueio absoluto de risco a dados pessoais
        combined = f"{goal_title} {content}".strip()
        if self._is_forbidden_action(combined):
            results.append(
                AgentStepResult(
                    step_id=make_id("step"),
                    title="Guardião de dados pessoais",
                    status="blocked",
                    detail="Ação bloqueada: o agente nunca apaga nem expõe dados pessoais.",
                )
            )
            return {
                "agent_status": "blocked_by_policy",
                "plan": asdict(plan),
                "steps": [asdict(r) for r in results],
                "summary": "Ação bloqueada por proteção de dados pessoais.",
            }

        # Passo 3: execução de ferramenta se indicada
        if tool_name:
            fn = self._tools.get(tool_name)
            if fn is None:
                results.append(
                    AgentStepResult(
                        step_id=make_id("step"),
                        title=f"Ferramenta {tool_name}",
                        status="blocked",
                        detail="Ferramenta não registrada.",
                    )
                )
            else:
                out = fn(account_id, tool_payload or {"content": content})
                results.append(
                    AgentStepResult(
                        step_id=make_id("step"),
                        title=f"Execução: {tool_name}",
                        status="completed",
                        detail="Ferramenta executada e resultado retornado.",
                        output=out,
                    )
                )
        else:
            results.append(
                AgentStepResult(
                    step_id=make_id("step"),
                    title="Planejamento concluído",
                    status="completed",
                    detail=f"Plano '{plan.goal_title}' montado com {len(plan.steps)} etapas.",
                )
            )

        self.guard.record_event(account_id, "agent_loop_completed", f"Objetivo concluído: {goal_title}", {"quota": quota})
        return {
            "agent_status": "executed",
            "quota": quota,
            "plan": asdict(plan),
            "steps": [asdict(r) for r in results],
            "summary": f"Agente concluiu o ciclo para '{goal_title}'.",
        }

    def execute_approved_action(
        self,
        account_id: str,
        action_type: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Executa de fato uma ação aprovada pelo usuário no motor do agente."""
        self.storage.validate_account_id(account_id)
        data = dict(payload or {})
        combined = f"{action_type} {data}"
        if self._is_forbidden_action(combined):
            raise PermissionError("Execução bloqueada: o agente nunca apaga nem expõe dados pessoais.")

        if action_type == "record_study_note":
            note_text = str(data.get("content") or data.get("title") or "Nota aprovada pelo usuário.")
            category = str(data.get("category") or "approved_evolution")
            return self.run_agent_loop(
                account_id=account_id,
                goal_title=f"Executar proposta: {category}",
                content=note_text,
                tool_name="save_agent_note",
                tool_payload={"category": category, "content": note_text},
            )

        if action_type == "run_tool":
            tool_name = str(data.get("tool_name") or "inspect_account_state")
            tool_payload = data.get("tool_payload") if isinstance(data.get("tool_payload"), dict) else data
            return self.run_agent_loop(
                account_id=account_id,
                goal_title=f"Executar ferramenta aprovada: {tool_name}",
                content=str(tool_payload),
                tool_name=tool_name,
                tool_payload=tool_payload,
            )

        return self.run_agent_loop(
            account_id=account_id,
            goal_title=f"Executar ação aprovada: {action_type}",
            content=str(data),
            tool_name="inspect_account_state",
            tool_payload=data,
        )

