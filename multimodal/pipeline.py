from __future__ import annotations

import ast
import json
import mimetypes
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Protocol

from core.engine import FlashAgentEngine
from core.models import ExecutionPlan, MemoryRecord, make_id, utc_now_iso
from core.storage import IsolatedAccountStorage
from multimodal.language import LanguageDetection, detect_language, normalize_language

SUPPORTED_MODALITIES = ("text", "audio", "image", "document", "video", "code")


class ModelAdapter(Protocol):
    def generate(self, prompt: str, language: str, context_memories: list[str]) -> dict[str, Any]:
        ...


class GeminiRestModelAdapter:
    """Adaptador real para Gemini via REST quando GEMINI_API_KEY está definida."""

    def __init__(self, model: str | None = None, api_key: str | None = None) -> None:
        raw_model = (model or os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")).strip()
        self.model = raw_model.removeprefix("models/")
        self.api_key = (api_key or os.getenv("GEMINI_API_KEY", "")).strip()

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _call_gemini(self, prompt: str) -> dict[str, Any]:
        if not self.api_key:
            return {
                "live_model_used": False,
                "model": self.model,
                "reason": "GEMINI_API_KEY não configurada no ambiente.",
                "response_text": None,
            }

        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent?key={self.api_key}"
        )
        body = json.dumps(
            {"contents": [{"parts": [{"text": prompt}]}]}
        ).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            candidates = payload.get("candidates") or []
            parts = (candidates[0].get("content") or {}).get("parts") or [] if candidates else []
            text_out = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
            return {
                "live_model_used": True,
                "model": self.model,
                "response_text": text_out,
            }
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                pass
            return {
                "live_model_used": False,
                "model": self.model,
                "reason": f"HTTPError {exc.code} ({exc.reason}): {err_body}",
                "response_text": None,
            }
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError) as exc:
            return {
                "live_model_used": False,
                "model": self.model,
                "reason": f"Falha na chamada ao modelo externo: {type(exc).__name__}: {exc}",
                "response_text": None,
            }

    def generate(self, prompt: str, language: str, context_memories: list[str]) -> dict[str, Any]:
        mem_block = "\n".join(f"- {m}" for m in context_memories[-8:])
        system_instruction = (
            f"És o agente autónomo FLASH. Responde no idioma '{language}'. "
            "Sê objetivo, focado em planeamento, execução real e verificação."
        )
        full_prompt = f"{system_instruction}\n\nMemória recente da conta:\n{mem_block}\n\nPedido:\n{prompt}"
        return self._call_gemini(full_prompt)

    def plan_steps(
        self,
        goal_title: str,
        goal_detail: str,
        language: str,
        available_tools: list[str],
        context_memories: list[str],
    ) -> dict[str, Any]:
        mem_block = "\n".join(f"- {m}" for m in context_memories[-6:])
        tools_str = ", ".join(available_tools)
        planner_prompt = (
            "És o planeador do agente FLASH. Devolve APENAS um JSON válido (sem markdown, sem comentários) "
            "no formato: {\"reply\": \"...\", \"steps\": [{\"description\": \"...\", \"tool_name\": \"...\", \"tool_input\": {...}}]}.\n"
            f"Idioma de resposta em 'reply': '{language}'.\n"
            f"Ferramentas disponíveis e reais no motor: [{tools_str}].\n"
            "Regras: usa APENAS ferramentas da lista acima. Se o objetivo exigir consultar ou executar algo no sistema "
            "(ex.: espaço em disco, ficheiros, versão, ambiente), inclui um passo com 'run_command' e 'tool_input': {'command': '...'}. "
            "Se existir uma skill ativa (começada por 'skill_'), podes usá-la quando fizer sentido. "
            f"Memória recente:\n{mem_block}\n"
            f"Objetivo: {goal_title}\nDetalhes: {goal_detail}"
        )
        raw_res = self._call_gemini(planner_prompt)
        if not raw_res.get("live_model_used") or not raw_res.get("response_text"):
            return {"planned_by_model": False, "steps": [], "reply": None, "raw": raw_res}

        txt = str(raw_res["response_text"]).strip()
        if txt.startswith("```"):
            lines = [ln for ln in txt.splitlines() if not ln.strip().startswith("```")]
            txt = "\n".join(lines).strip()

        try:
            parsed = json.loads(txt)
            raw_steps = parsed.get("steps")
            if not isinstance(raw_steps, list):
                return {"planned_by_model": False, "steps": [], "reply": parsed.get("reply"), "raw": raw_res}

            valid_steps: list[dict[str, Any]] = []
            for item in raw_steps:
                if not isinstance(item, dict):
                    continue
                t_name = str(item.get("tool_name", "")).strip()
                t_input = item.get("tool_input")
                if t_name not in available_tools or not isinstance(t_input, dict):
                    continue
                valid_steps.append(
                    {
                        "description": str(item.get("description") or f"Executar {t_name}").strip(),
                        "tool_name": t_name,
                        "tool_input": t_input,
                    }
                )

            return {
                "planned_by_model": len(valid_steps) > 0,
                "steps": valid_steps,
                "reply": parsed.get("reply"),
                "raw": raw_res,
            }
        except json.JSONDecodeError as exc:
            return {
                "planned_by_model": False,
                "steps": [],
                "reply": None,
                "error": f"JSON inválido do planeador: {exc}",
                "raw": raw_res,
            }


@dataclass
class MultimodalArtifact:
    artifact_id: str
    account_id: str
    modality: str
    language: str
    source_ref: str
    summary: str
    extracted_data: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=utc_now_iso)


class MultimodalProcessor:
    """Processa texto, áudio/voz, imagem, documento, vídeo e código por conta."""

    def __init__(self, storage: IsolatedAccountStorage) -> None:
        self.storage = storage

    def recall_context(self, account_id: str, limit: int = 10) -> list[str]:
        records = self.storage.list_memories(account_id)
        return [r.content for r in records[-limit:]]

    @staticmethod
    def build_voice_output(text: str, language: str, speaking: bool = True) -> dict[str, Any]:
        return {
            "speaking": speaking,
            "presence_state": "SPEAKING" if speaking else "READY",
            "language": language,
            "spoken_text": text,
            "voice_channel": "tts_ready",
        }

    def _artifacts_dir(self, account_id: str) -> Path:
        acc_dir = self.storage._account_dir(account_id)
        out = acc_dir / "artifacts"
        out.mkdir(parents=True, exist_ok=True)
        return out

    def _save_artifact(self, artifact: MultimodalArtifact) -> Path:
        out_dir = self._artifacts_dir(artifact.account_id)
        path = out_dir / f"{artifact.artifact_id}.json"
        path.write_text(json.dumps(asdict(artifact), ensure_ascii=False, indent=2), encoding="utf-8")
        self.storage.save_memory(
            MemoryRecord(
                record_id=make_id("mem"),
                account_id=artifact.account_id,
                category="multimodal",
                content=f"[{artifact.modality}:{artifact.language}] {artifact.summary}",
                metadata={"artifact_id": artifact.artifact_id, "source_ref": artifact.source_ref},
            )
        )
        return path

    @staticmethod
    def _inspect_file_meta(file_path: Path) -> dict[str, Any]:
        exists = file_path.exists() and file_path.is_file()
        size_bytes = file_path.stat().st_size if exists else 0
        mime_type, _ = mimetypes.guess_type(str(file_path))
        return {
            "path": str(file_path),
            "exists": exists,
            "size_bytes": size_bytes,
            "suffix": file_path.suffix.lower(),
            "mime_type": mime_type or "application/octet-stream",
        }

    def analyze_code(
        self,
        account_id: str,
        code: str,
        language: str | None = None,
        source_ref: str = "inline_code",
    ) -> MultimodalArtifact:
        lang_info: LanguageDetection = detect_language(code, normalize_language(language))
        syntax_ok = False
        syntax_error: str | None = None
        functions: list[str] = []
        classes: list[str] = []
        imports: list[str] = []

        try:
            tree = ast.parse(code)
            syntax_ok = True
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef):
                    functions.append(node.name)
                elif isinstance(node, ast.ClassDef):
                    classes.append(node.name)
                elif isinstance(node, ast.Import):
                    imports.extend(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imports.append(node.module)
        except SyntaxError as exc:
            syntax_error = f"Linha {exc.lineno}: {exc.msg}"

        summary = (
            f"Código analisado ({'válido' if syntax_ok else 'erro de sintaxe'}): "
            f"{len(functions)} função(ões), {len(classes)} classe(s), {len(imports)} import(s)."
            if syntax_ok
            else f"Erro de sintaxe no código: {syntax_error}"
        )

        art = MultimodalArtifact(
            artifact_id=make_id("art_code"),
            account_id=account_id,
            modality="code",
            language=lang_info.language,
            source_ref=source_ref,
            summary=summary,
            extracted_data={
                "syntax_ok": syntax_ok,
                "syntax_error": syntax_error,
                "functions": functions,
                "classes": classes,
                "imports": sorted(set(imports)),
                "line_count": len(code.splitlines()),
            },
        )
        self._save_artifact(art)
        return art

    def generate_image(
        self,
        account_id: str,
        prompt: str,
        language: str | None = None,
        size: str = "1024x1024",
    ) -> MultimodalArtifact:
        import os
        import urllib.request

        clean_prompt = (prompt or "").strip()
        if not clean_prompt:
            raise ValueError("Descrição da imagem (prompt) não pode estar vazia.")

        lang_det = detect_language(clean_prompt, preferred_language=normalize_language(language))
        api_url = os.getenv("IMAGE_GEN_API_URL", "").strip()
        api_key = os.getenv("IMAGE_GEN_API_KEY", "").strip() or os.getenv("OPENAI_API_KEY", "").strip()

        image_url = None
        provider_status = "pending_provider_config"

        if api_url and api_key:
            try:
                req_body = json.dumps({"prompt": clean_prompt, "size": size}).encode("utf-8")
                req = urllib.request.Request(
                    api_url,
                    data=req_body,
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {api_key}",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=30) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                    image_url = payload.get("url") or (
                        (payload.get("data") or [{}])[0].get("url")
                    )
                    provider_status = "generated" if image_url else "provider_response_without_url"
            except Exception as exc:
                provider_status = f"provider_error: {exc}"

        summary = (
            f"Imagem gerada para '{clean_prompt[:90]}'"
            if image_url
            else f"Solicitação de imagem registada ({provider_status}): '{clean_prompt[:90]}'"
        )
        art = MultimodalArtifact(
            artifact_id=make_id("art_img_gen"),
            account_id=account_id,
            modality="image",
            language=lang_det.language,
            source_ref=image_url or "image_generation_request",
            summary=summary,
            extracted_data={
                "prompt": clean_prompt,
                "size": size,
                "image_url": image_url,
                "status": provider_status,
            },
        )
        self._save_artifact(art)
        return art

    def process_input(
        self,
        account_id: str,
        modality: str,
        content: str = "",
        file_path: str | Path | None = None,
        language: str | None = None,
        transcript_or_caption: str = "",
    ) -> tuple[MultimodalArtifact, LanguageDetection]:
        if modality not in SUPPORTED_MODALITIES:
            raise ValueError(f"Modalidade não suportada: '{modality}'. Use uma de {SUPPORTED_MODALITIES}.")

        preferred = normalize_language(language)
        combined_text = " ".join(part for part in (content, transcript_or_caption) if part).strip()
        lang_det = detect_language(combined_text, preferred_language=preferred)
        if preferred:
            lang_det.language = preferred

        if modality == "code":
            code_text = content
            if not code_text and file_path:
                p = Path(file_path)
                if p.exists() and p.is_file():
                    code_text = p.read_text(encoding="utf-8", errors="replace")
            art = self.analyze_code(
                account_id=account_id,
                code=code_text,
                language=lang_det.language,
                source_ref=str(file_path) if file_path else "text_input",
            )
            return art, lang_det

        meta = self._inspect_file_meta(Path(file_path)) if file_path else {}

        if modality == "text":
            summary = f"Texto recebido ({len(content)} caracteres) em {lang_det.label}."
            extracted = {"char_count": len(content), "word_count": len(content.split()), "text": content}
            source_ref = "direct_text"
        elif modality == "document":
            doc_text = content
            if not doc_text and meta.get("exists") and meta.get("suffix") in {".txt", ".md", ".csv", ".json", ".log"}:
                doc_text = Path(file_path).read_text(encoding="utf-8", errors="replace")  # type: ignore[arg-type]
            summary = f"Documento processado ({meta.get('suffix', 'texto')}) com {len(doc_text.split())} palavras."
            extracted = {"file": meta, "word_count": len(doc_text.split()), "preview": doc_text[:300]}
            source_ref = str(file_path or "inline_document")
        elif modality in {"audio", "video", "image"}:
            effective_desc = transcript_or_caption or content or f"Entrada {modality} registada."
            summary = f"Entrada {modality} processada em {lang_det.label}: {effective_desc[:140]}"
            extracted = {
                "file": meta,
                "transcript_or_caption": effective_desc,
                "voice_ready": modality == "audio",
            }
            source_ref = str(file_path or f"stream_{modality}")
        else:
            raise ValueError(f"Modalidade não tratada: {modality}")

        art = MultimodalArtifact(
            artifact_id=make_id(f"art_{modality}"),
            account_id=account_id,
            modality=modality,
            language=lang_det.language,
            source_ref=source_ref,
            summary=summary,
            extracted_data=extracted,
        )
        self._save_artifact(art)
        return art, lang_det


class MultimodalAgentBridge:
    """Liga o processamento multimodal, memória contextual, planeamento e modelo ao FlashAgentEngine."""

    def __init__(
        self,
        engine: FlashAgentEngine,
        processor: MultimodalProcessor,
        model_adapter: ModelAdapter | None = None,
    ) -> None:
        self.engine = engine
        self.processor = processor
        self.model_adapter = model_adapter or GeminiRestModelAdapter()
        self._register_multimodal_tools()

    def _register_multimodal_tools(self) -> None:
        def inspect_code_tool(account_id: str, payload: dict[str, Any]) -> dict[str, Any]:
            code = str(payload.get("code", ""))
            lang = payload.get("language")
            art = self.processor.analyze_code(account_id=account_id, code=code, language=lang)
            return {
                "artifact_id": art.artifact_id,
                "summary": art.summary,
                "syntax_ok": art.extracted_data.get("syntax_ok"),
            }

        self.engine.register_tool("inspect_code", inspect_code_tool)

    def _available_tools_for_account(self, account_id: str) -> list[str]:
        all_names = sorted(self.engine._tools.keys())
        return [
            name for name in all_names
            if not name.startswith("skill_") or name.startswith(f"skill_{account_id}_")
        ]

    def submit_goal(
        self,
        account_id: str,
        goal_title: str,
        modality: str = "text",
        content: str = "",
        file_path: str | Path | None = None,
        language: str | None = None,
        transcript_or_caption: str = "",
        auto_run: bool = True,
    ) -> tuple[ExecutionPlan, MultimodalArtifact, LanguageDetection, dict[str, Any]]:
        prior_memories = self.processor.recall_context(account_id, limit=10)
        artifact, lang_det = self.processor.process_input(
            account_id=account_id,
            modality=modality,
            content=content,
            file_path=file_path,
            language=language,
            transcript_or_caption=transcript_or_caption,
        )

        available_tools = self._available_tools_for_account(account_id)
        detail_text = content or transcript_or_caption or artifact.summary
        planned_by_model = False
        steps: list[dict[str, Any]] = []
        planner_reply: str | None = None

        if hasattr(self.model_adapter, "plan_steps"):
            plan_res = self.model_adapter.plan_steps(  # type: ignore[attr-defined]
                goal_title=goal_title,
                goal_detail=detail_text,
                language=lang_det.language,
                available_tools=available_tools,
                context_memories=prior_memories,
            )
            if plan_res.get("planned_by_model") and plan_res.get("steps"):
                planned_by_model = True
                steps = list(plan_res["steps"])
                planner_reply = plan_res.get("reply")

        if not steps:
            steps = [
                {
                    "description": f"Registar resumo multimodal ({artifact.modality}) na memória da conta",
                    "tool_name": "remember",
                    "tool_input": {
                        "category": "multimodal_goal",
                        "content": artifact.summary,
                        "metadata": {
                            "artifact_id": artifact.artifact_id,
                            "language": lang_det.language,
                            "context_recalled_count": len(prior_memories),
                        },
                    },
                }
            ]
            if modality == "code" and content:
                steps.append(
                    {
                        "description": "Auditar estrutura sintática do código submetido",
                        "tool_name": "inspect_code",
                        "tool_input": {"code": content, "language": lang_det.language},
                    }
                )
            steps.append(
                {
                    "description": "Gravar ponto de continuidade da tarefa multimodal",
                    "tool_name": "checkpoint",
                    "tool_input": {
                        "note": f"Tarefa '{goal_title}' ({artifact.modality}/{lang_det.language}) registada."
                    },
                }
            )

        enriched_content = f"{artifact.summary} [idioma: {lang_det.language}]".strip()
        plan = self.engine.build_plan(
            account_id=account_id,
            goal_title=goal_title,
            content=enriched_content,
        )

        exec_notes = []
        plan_status = "planned"
        loop_out: dict = {}
        if auto_run:
            loop_out = self.engine.run_agent_loop(
                account_id=account_id,
                goal_title=goal_title,
                content=enriched_content,
                tool_name="inspect_account_state",
            )
            plan_status = str(loop_out.get("agent_status") or "executed")
            for st in loop_out.get("steps", []):
                if st.get("status") == "completed":
                    exec_notes.append(f"{st.get('title')}: {st.get('output') or st.get('detail')}")

        model_result = self.model_adapter.generate(
            prompt=(
                f"Objetivo: {goal_title}\nConteúdo: {detail_text}\n"
                f"Passos executados ({plan_status}):\n" + "\n".join(exec_notes)
            ),
            language=lang_det.language,
            context_memories=prior_memories,
        )
        if planner_reply and not model_result.get("response_text"):
            model_result["response_text"] = planner_reply

        voice_out = self.processor.build_voice_output(
            text=model_result.get("response_text") or artifact.summary,
            language=lang_det.language,
            speaking=modality == "audio",
        )
        return plan, artifact, lang_det, {
            "model": model_result,
            "voice": voice_out,
            "context_count": len(prior_memories),
            "planned_by_model": planned_by_model,
            "available_tools": available_tools,
            "plan_status": plan_status,
            "agent_loop": loop_out,
        }
