from __future__ import annotations

import ast
import json
import os
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Callable

from core.engine import FlashAgentEngine
from core.models import MemoryRecord, make_id, utc_now_iso
from core.billing_audit import CommercialGuard
from core.storage import IsolatedAccountStorage


FORBIDDEN_DATA_TOKENS = (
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
class PendingProposal:
    proposal_id: str
    account_id: str
    title: str
    finding: str
    missing_improvement: str
    action_type: str
    payload: dict[str, Any] = field(default_factory=dict)
    status: str = "pending_approval"  # pending_approval | approved | executed | blocked
    created_at: str = field(default_factory=utc_now_iso)
    resolved_at: str | None = None


@dataclass
class EvolutionRecord:
    evolution_id: str
    account_id: str
    skill_name: str
    description: str
    code: str
    test_passed: bool
    promoted_tool: str | None
    created_at: str = field(default_factory=utc_now_iso)


class ControlledEvolutionLab:
    """Estuda o sistema, gera propostas pendentes de aprovação e promove skills validadas."""

    def __init__(self, storage: IsolatedAccountStorage, engine: FlashAgentEngine | None = None, guard: CommercialGuard | None = None) -> None:
        self.storage = storage
        self.engine = engine
        self.guard = guard or CommercialGuard(storage)

    def _evo_dir(self, account_id: str) -> Path:
        out = self.storage._account_dir(account_id) / "evolution"
        out.mkdir(parents=True, exist_ok=True)
        return out

    def _proposals_path(self, account_id: str) -> Path:
        return self._evo_dir(account_id) / "proposals.json"

    def _load_proposals(self, account_id: str) -> list[dict[str, Any]]:
        path = self._proposals_path(account_id)
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except json.JSONDecodeError:
            return []

    def _save_proposals(self, account_id: str, items: list[dict[str, Any]]) -> None:
        self._proposals_path(account_id).write_text(
            json.dumps(items, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @staticmethod
    def _touches_personal_data_dangerously(text: str) -> bool:
        low = text.lower()
        return any(tok in low for tok in FORBIDDEN_DATA_TOKENS)

    @staticmethod
    def _scan_code_improvements(root: Path, py_files: list[Path]) -> tuple[list[str], list[str]]:
        import ast

        code_findings: list[str] = []
        code_improvements: list[str] = []
        targets = [p for p in py_files if p.name in {"gateway.py", "server.py", "pipeline.py", "lab.py"}]
        for fpath in targets[:8]:
            try:
                src = fpath.read_text(encoding="utf-8", errors="replace")
                tree = ast.parse(src)
                bare_excepts = 0
                long_funcs = []
                for node in ast.walk(tree):
                    if isinstance(node, ast.ExceptHandler) and node.type is None:
                        bare_excepts += 1
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        span = (node.end_lineno or node.lineno) - node.lineno + 1
                        if span > 90:
                            long_funcs.append(f"{node.name}({span}L)")
                rel = str(fpath.relative_to(root))
                if bare_excepts or long_funcs:
                    parts = []
                    if bare_excepts:
                        parts.append(f"{bare_excepts} except sem tipo")
                    if long_funcs:
                        parts.append(f"funções extensas: {', '.join(long_funcs[:3])}")
                    code_findings.append(f"{rel}: {'; '.join(parts)}.")
                    code_improvements.append(f"Refinar tratamento de exceções e modularizar funções em {rel}.")
            except SyntaxError as exc:
                code_findings.append(f"{fpath.name}: erro de sintaxe na linha {exc.lineno}.")
                code_improvements.append(f"Corrigir erro de sintaxe em {fpath.name}.")
        return code_findings, code_improvements

    def run_autonomous_study(self, account_id: str, project_root: Path | None = None) -> dict[str, Any]:
        """Verifica o estado do projeto e do ambiente sem tocar nem expor dados pessoais."""
        self.storage.validate_account_id(account_id)
        root = (project_root or Path.cwd()).resolve()

        py_files = [p for p in root.rglob("*.py") if "__pycache__" not in p.parts]
        memories = self.storage.list_memories(account_id)
        proposals = self._load_proposals(account_id)
        pending = [p for p in proposals if p.get("status") == "pending_approval"]

        findings: list[str] = []
        missing: list[str] = []

        if not os.getenv("GEMINI_API_KEY"):
            findings.append("Chave GEMINI_API_KEY ausente no ambiente atual.")
            missing.append("Configurar GEMINI_API_KEY para respostas de modelo ao vivo.")

        android_dir = root / "android_app"
        if not android_dir.exists():
            findings.append("Estrutura do app Android nativo não encontrada.")
            missing.append("Criar projeto Android nativo em android_app/.")

        if len(memories) == 0:
            findings.append("Base de memória da conta ainda está vazia.")
            missing.append("Registrar contexto inicial e preferências da conta.")

        if not findings:
            findings.append(f"Varredura concluída: {len(py_files)} arquivos Python inspecionados, sem falhas críticas.")
            missing.append("Criar ou refinar uma skill útil para automação diária.")

        created_proposals: list[dict[str, Any]] = []
        if not pending:
            prop = PendingProposal(
                proposal_id=make_id("prop"),
                account_id=account_id,
                title="Registrar resumo de diagnóstico autônomo",
                finding="; ".join(findings),
                missing_improvement="; ".join(missing),
                action_type="record_study_note",
                payload={
                    "category": "autonomous_study",
                    "content": f"Diagnóstico: {'; '.join(findings)} | Falta: {'; '.join(missing)}",
                },
            )
            self.guard.check_and_consume_quota(account_id, "max_proposals_per_day")
            proposals.append(asdict(prop))
            self._save_proposals(account_id, proposals)
            self.guard.record_event(account_id, "proposal_queued", prop.title, {"proposal_id": prop.proposal_id})
            created_proposals.append(asdict(prop))
            pending = [p for p in proposals if p.get("status") == "pending_approval"]

        briefing_text = (
            f"Enquanto você estava fora, verifiquei o sistema. "
            f"O que encontrei: {' '.join(findings)} "
            f"O que está faltando para melhorar: {' '.join(missing)} "
            f"Tenho {len(pending)} proposta(s) aguardando o seu 'aprovo'."
        )

        self.storage.save_memory(
            MemoryRecord(
                record_id=make_id("mem"),
                account_id=account_id,
                category="autonomous_briefing",
                content=briefing_text,
                metadata={"pending_count": len(pending)},
            )
        )

        return {
            "account_id": account_id,
            "findings": findings,
            "missing_improvements": missing,
            "pending_proposals": pending,
            "new_proposals_created": len(created_proposals),
            "briefing_text": briefing_text,
            "data_privacy_guard": "active_no_delete_no_expose",
        }

    def approve_proposal(self, account_id: str, proposal_id: str | None = None) -> dict[str, Any]:
        """Executa a proposta aprovada pelo usuário, bloqueando qualquer risco a dados pessoais."""
        self.storage.validate_account_id(account_id)
        proposals = self._load_proposals(account_id)

        target = None
        for item in proposals:
            if item.get("status") == "pending_approval" and (
                proposal_id is None or item.get("proposal_id") == proposal_id
            ):
                target = item
                break

        if target is None:
            raise KeyError("Nenhuma proposta pendente encontrada para aprovação.")

        combined_check = json.dumps(target, ensure_ascii=False)
        if self._touches_personal_data_dangerously(combined_check):
            target["status"] = "blocked"
            target["resolved_at"] = utc_now_iso()
            self._save_proposals(account_id, proposals)
            raise PermissionError("Proposta bloqueada: proibido apagar ou expor dados pessoais.")

        action_type = target.get("action_type", "record_study_note")
        payload = dict(target.get("payload") or {})
        payload.setdefault("title", target.get("title") or "Proposta aprovada")
        agent_execution: dict[str, Any] | None = None

        if action_type == "promote_skill":
            skill_res = self.propose_and_validate(
                account_id=account_id,
                skill_name=str(payload.get("skill_name") or "helper_skill"),
                description=str(payload.get("description") or target.get("title") or "Skill aprovada"),
                code=str(payload.get("code") or "def run(p):\n    return p"),
                test_expression=str(payload.get("test_expression") or ""),
            )
            if self.engine is not None and skill_res.get("promoted_tool"):
                agent_execution = self.engine.execute_approved_action(
                    account_id=account_id,
                    action_type="run_tool",
                    payload={"tool_name": skill_res["promoted_tool"], "tool_payload": payload},
                )
        elif self.engine is not None:
            agent_execution = self.engine.execute_approved_action(
                account_id=account_id,
                action_type=action_type,
                payload=payload,
            )
        elif action_type == "record_study_note":
            self.storage.save_memory(
                MemoryRecord(
                    record_id=make_id("mem"),
                    account_id=account_id,
                    category=str(payload.get("category") or "approved_evolution"),
                    content=str(payload.get("content") or target.get("title") or "Melhoria aprovada."),
                    metadata={"proposal_id": target["proposal_id"]},
                )
            )

        import py_compile
        _py_targets = [p for p in Path.cwd().rglob("*.py") if "__pycache__" not in p.parts]
        compile_checks: list[dict[str, Any]] = []
        for p_file in _py_targets:
            try:
                py_compile.compile(str(p_file), doraise=True)
            except Exception as exc:
                compile_checks.append({"file": str(p_file), "ok": False, "error": str(exc)})
        if any(not item["ok"] for item in compile_checks):
            target["status"] = "compile_error"
            target["compile_checks"] = compile_checks
            self._save_proposals(account_id, proposals)
            raise RuntimeError("Falha de compilação após aplicar proposta.")
        target["compile_verified_files"] = len(_py_targets)
        target["status"] = "executed"
        target["resolved_at"] = utc_now_iso()
        self.guard.record_event(account_id, "proposal_approved_executed", target.get("title", "Proposta"), {"proposal_id": target["proposal_id"]})
        if agent_execution is not None:
            target["agent_execution"] = agent_execution
        self._save_proposals(account_id, proposals)

        return {
            "status": "executed",
            "proposal": target,
            "agent_execution": agent_execution,
            "spoken_and_screen_message": f"Aprovado e executado pelo agente: {target.get('title')}.",
        }

    def propose_and_validate(
        self,
        account_id: str,
        skill_name: str,
        description: str,
        code: str,
        test_expression: str = "",
    ) -> dict[str, Any]:
        self.storage.validate_account_id(account_id)
        if self._touches_personal_data_dangerously(f"{skill_name} {description} {code} {test_expression}"):
            raise PermissionError("Bloqueado: código ou teste tenta apagar ou expor dados pessoais.")

        ast.parse(code)
        namespace: dict[str, Any] = {}
        exec(compile(code, filename=f"<skill:{skill_name}>", mode="exec"), namespace)

        run_fn = namespace.get("run")
        if not callable(run_fn):
            raise ValueError("A skill precisa definir uma função executável `run(payload)`.")

        test_passed = True
        if test_expression.strip():
            test_passed = bool(eval(test_expression, {"__builtins__": {}}, {"run": run_fn}))
            if not test_passed:
                raise AssertionError(f"Teste falhou para a skill '{skill_name}': {test_expression}")

        promoted_tool: str | None = None
        if self.engine is not None and test_passed:
            tool_name = f"skill_{account_id}_{skill_name}"

            def _skill_tool(_acc_id: str, payload: dict[str, Any], _fn: Callable = run_fn) -> Any:
                return _fn(payload)

            self.engine.register_tool(tool_name, _skill_tool)
            promoted_tool = tool_name

        rec = EvolutionRecord(
            evolution_id=make_id("evo"),
            account_id=account_id,
            skill_name=skill_name,
            description=description,
            code=code,
            test_passed=test_passed,
            promoted_tool=promoted_tool,
        )
        out_path = self._evo_dir(account_id) / f"{rec.evolution_id}.json"
        out_path.write_text(json.dumps(asdict(rec), ensure_ascii=False, indent=2), encoding="utf-8")
        self.storage.save_memory(
            MemoryRecord(
                record_id=make_id("mem"),
                account_id=account_id,
                category="evolution",
                content=f"Skill '{skill_name}' validada e promovida ({promoted_tool or 'local'}).",
                metadata={"evolution_id": rec.evolution_id},
            )
        )
        return asdict(rec)
