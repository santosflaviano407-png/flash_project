from __future__ import annotations

import hmac
import json
import os
import time
import urllib.parse
import urllib.request
from dataclasses import asdict
from pathlib import Path
import re
from typing import Any

from fastapi import FastAPI, File, Form, UploadFile, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv_if_present(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


# Carrega .env apenas se existir (útil local); em servidor remoto use env vars reais
_load_dotenv_if_present(BASE_DIR / ".env")

from core.engine import FlashAgentEngine
from core.storage import AccountStorageError, IsolatedAccountStorage
from evolution.lab import ControlledEvolutionLab
from flash_platform.gateway import COMMERCIAL_PLANS, FlashPlatformGateway
from multimodal.pipeline import MultimodalAgentBridge, MultimodalProcessor
from core.billing_audit import CommercialGuard
from core.onboarding import OnboardingManager

DATA_DIR = Path(os.getenv("FLASH_DATA_DIR", str(BASE_DIR / "data"))).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
UI_DIR = BASE_DIR / "ui"

storage = IsolatedAccountStorage(DATA_DIR / "accounts")
guard = CommercialGuard(storage)
onboarding = OnboardingManager(storage)
engine = FlashAgentEngine(storage)
processor = MultimodalProcessor(storage)
bridge = MultimodalAgentBridge(engine, processor)
evolution_lab = ControlledEvolutionLab(storage, engine=engine)
gateway = FlashPlatformGateway(
    storage=storage,
    engine=engine,
    bridge=bridge,
    evolution_lab=evolution_lab,
    registry_path=Path(os.environ.get("FLASH_REGISTRY_PATH") or (DATA_DIR / "platform_accounts.json")),
)

app = FastAPI(title="FLASH Autonomous Platform API", version="1.0.0")

raw_origins = os.getenv("FLASH_ALLOWED_ORIGINS", "*").strip()
allow_origins = ["*"] if raw_origins == "*" else [o.strip() for o in raw_origins.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class RegisterAccountRequest(BaseModel):
    account_id: str = Field(..., min_length=3, max_length=64)
    display_name: str
    access_secret: str = Field(..., min_length=4)
    plan_code: str = "starter"
    preferred_language: str = "pt"


class UpgradePlanRequest(BaseModel):
    account_id: str
    access_secret: str
    new_plan_code: str


class CreatorSkillRequest(BaseModel):
    account_id: str
    access_secret: str
    skill_name: str
    description: str
    code: str
    test_expression: str = ""


class DispatchGoalRequest(BaseModel):
    account_id: str
    access_secret: str
    goal_title: str
    modality: str = "text"
    content: str = ""
    language: str | None = None


@app.get("/")
def serve_hologram_ui() -> FileResponse:
    web_path = Path(__file__).resolve().parent.parent / "web" / "index.html"
    if web_path.exists():
        return FileResponse(web_path)
    index_path = UI_DIR / "hologram.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Interface não encontrada.")
    return FileResponse(index_path)

@app.get("/app")
def serve_web_app() -> FileResponse:
    web_path = Path(__file__).resolve().parent.parent / "web" / "index.html"
    if not web_path.exists():
        raise HTTPException(status_code=404, detail="Interface Web não encontrada.")
    return FileResponse(web_path)


@app.get("/v1/health")
def health() -> dict[str, Any]:
    return {
        "status": "online",
        "system": "FLASH",
        "active_model": bridge.model_adapter.model,  # type: ignore[attr-defined]
        "model_configured": bridge.model_adapter.is_configured,  # type: ignore[attr-defined]
        "plans": list(COMMERCIAL_PLANS.keys()),
        "android_native_ready": True,
    }



class LoginAccountRequest(BaseModel):
    account_id: str
    access_secret: str

@app.post("/v1/accounts/login")
def login_account(req: LoginAccountRequest) -> dict[str, Any]:
    try:
        acc = gateway.authenticate(account_id=req.account_id, access_secret=req.access_secret)
        return {
            "account_id": acc.account_id,
            "display_name": acc.display_name,
            "plan": acc.plan_code,
            "preferred_language": acc.preferred_language,
        }
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

@app.post("/v1/accounts/register")
def register_account(req: RegisterAccountRequest) -> dict[str, Any]:
    try:
        acc = gateway.register_account(
            account_id=req.account_id,
            display_name=req.display_name,
            access_secret=req.access_secret,
            plan_code=req.plan_code,
            preferred_language=req.preferred_language,
        )
        return {
            "account_id": acc.account_id,
            "display_name": acc.display_name,
            "plan_code": acc.plan_code,
            "preferred_language": acc.preferred_language,
            "presence": asdict(gateway.get_presence_snapshot(acc.account_id)),
        }
    except (ValueError, AccountStorageError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/v1/accounts/upgrade")
def upgrade_plan(req: UpgradePlanRequest) -> dict[str, Any]:
    try:
        gateway.authenticate(req.account_id, req.access_secret)
        if req.new_plan_code.strip().lower() != "starter":
            raise HTTPException(
                status_code=402,
                detail="Upgrade para planos pagos exige pagamento real confirmado.",
            )
        acc = gateway.upgrade_plan(req.account_id, req.new_plan_code)
        return {
            "account_id": acc.account_id,
            "plan_code": acc.plan_code,
            "presence": asdict(gateway.get_presence_snapshot(acc.account_id)),
        }
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/v1/creator/skills")
def publish_creator_skill(req: CreatorSkillRequest) -> dict[str, Any]:
    try:
        gateway.authenticate(req.account_id, req.access_secret)
        result = gateway.creator_publish_skill(
            account_id=req.account_id,
            skill_name=req.skill_name,
            description=req.description,
            code=req.code,
            test_expression=req.test_expression,
        )
        return {
            "evolution": result,
            "presence": asdict(gateway.get_presence_snapshot(req.account_id)),
        }
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc



ALLOWED_UPLOAD_EXTENSIONS = {
    ".pdf", ".txt", ".md", ".csv", ".json", ".log",
    ".png", ".jpg", ".jpeg", ".webp",
}
MAX_UPLOAD_BYTES = 15 * 1024 * 1024


@app.post("/v1/uploads")
async def upload_multimodal_file(
    account_id: str = Form(...),
    access_secret: str = Form(...),
    file: UploadFile = File(...),
    caption: str = Form(""),
    language: str | None = Form(None),
) -> dict[str, Any]:
    storage.validate_account_id(account_id)
    try:
        acc = gateway.authenticate(account_id=account_id, access_secret=access_secret)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Acesso não autorizado. Verifique os dados da conta.") from exc

    filename = Path(file.filename or "arquivo").name
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Tipo de ficheiro não suportado: {ext or 'sem extensão'}")

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Ficheiro vazio.")
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Ficheiro excede o limite máximo de 15 MB.")

    acc_uploads = storage._account_dir(acc.account_id) / "uploads"
    acc_uploads.mkdir(parents=True, exist_ok=True)
    safe_name = f"{Path(filename).stem}_{len(raw_bytes)}{ext}"
    dest_path = acc_uploads / safe_name
    dest_path.write_bytes(raw_bytes)

    modality = "image" if ext in {".png", ".jpg", ".jpeg", ".webp"} else "document"
    artifact, lang_det = processor.process_input(
        account_id=acc.account_id,
        modality=modality,
        content=caption,
        file_path=dest_path,
        language=language or acc.preferred_language,
        transcript_or_caption=caption,
    )
    return {
        "status": "uploaded",
        "file_name": safe_name,
        "size_bytes": len(raw_bytes),
        "modality": modality,
        "language": lang_det.language,
        "artifact": {
            "artifact_id": artifact.artifact_id,
            "summary": artifact.summary,
            "extracted_data": artifact.extracted_data,
        },
    }

@app.post("/v1/dispatch")
def dispatch_goal(req: DispatchGoalRequest) -> dict[str, Any]:
    try:
        spoken_text = f"{req.goal_title or ''} {req.content or ''}".strip().lower()
        cleaned = re.sub(r"[^a-z0-9à-ú,\s]", " ", spoken_text)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if cleaned in {
            "eu aprovo", "aprovo", "autorizo", "eu autorizo",
            "0 aprovo", "zero aprovo", "0, aprovo", "zero, aprovo",
            "aprovo 0", "aprovo zero", "autorizo 0", "autorizo zero",
        }:
            try:
                gateway.authenticate(req.account_id, req.access_secret)
                result = evolution_lab.approve_proposal(account_id=req.account_id, proposal_id=None)
                presence = asdict(gateway.get_presence_snapshot(req.account_id))
                return {
                    "status": "proposal_approved_and_executed",
                    "execution": result,
                    "voice": processor.build_voice_output(result["spoken_and_screen_message"], presence["active_language"], speaking=True),
                    "presence": presence,
                }
            except KeyError:
                pass
        return gateway.android_native_dispatch(
            account_id=req.account_id,
            access_secret=req.access_secret,
            goal_title=req.goal_title,
            modality=req.modality,
            content=req.content,
            language=req.language,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except (ValueError, AccountStorageError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/v1/presence/{account_id}")
def get_presence(account_id: str) -> dict[str, Any]:
    try:
        storage.validate_account_id(account_id)
        return asdict(gateway.get_presence_snapshot(account_id))
    except AccountStorageError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class ApproveProposalRequest(BaseModel):
    account_id: str
    access_secret: str
    proposal_id: str | None = None


@app.get("/v1/presence/{account_id}/briefing")
def get_return_briefing(account_id: str) -> dict[str, Any]:
    try:
        storage.validate_account_id(account_id)
        briefing = evolution_lab.run_autonomous_study(account_id=account_id, project_root=BASE_DIR)
        presence = asdict(gateway.get_presence_snapshot(account_id))
        presence["avatar_mode"] = "SPEAKING"
        return {
            "briefing": briefing,
            "voice": processor.build_voice_output(briefing["briefing_text"], presence["active_language"], speaking=True),
            "presence": presence,
        }
    except AccountStorageError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/v1/proposals/approve")
def approve_pending_proposal(req: ApproveProposalRequest) -> dict[str, Any]:
    try:
        gateway.authenticate(req.account_id, req.access_secret)
        result = evolution_lab.approve_proposal(account_id=req.account_id, proposal_id=req.proposal_id)
        presence = asdict(gateway.get_presence_snapshot(req.account_id))
        return {
            "execution": result,
            "voice": processor.build_voice_output(result["spoken_and_screen_message"], presence["active_language"], speaking=True),
            "presence": presence,
        }
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AccountStorageError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

class PlanUpdateRequest(BaseModel):
    account_id: str
    access_secret: str
    tier: str


@app.get("/v1/commercial/{account_id}/status")
def commercial_status(account_id: str) -> dict:
    storage.validate_account_id(account_id)
    tier = guard.get_plan_tier(account_id)
    events = guard.list_audit_events(account_id, limit=25)
    return {
        "account_id": account_id,
        "plan_tier": tier,
        "recent_audit_events": events,
    }


@app.post("/v1/commercial/plan")
def update_commercial_plan(req: PlanUpdateRequest) -> dict:
    storage.validate_account_id(req.account_id)
    try:
        gateway.authenticate(req.account_id, req.access_secret)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Acesso não autorizado. Verifique os dados da conta.") from exc
    target_tier = req.tier.strip().lower()
    if target_tier != "starter":
        raise HTTPException(
            status_code=402,
            detail="Upgrade para planos pagos exige checkout com pagamento real. Utilize o fluxo de assinatura.",
        )
    try:
        updated = guard.set_plan(req.account_id, target_tier)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "updated", "plan": updated}

class OnboardingRequest(BaseModel):
    account_id: str
    access_secret: str
    display_name: str = "Usuário FLASH"
    language: str = "pt"
    timezone: str = "UTC"


@app.post("/v1/onboarding/configure")
def configure_onboarding(req: OnboardingRequest) -> dict:
    storage.validate_account_id(req.account_id)
    try:
        gateway.authenticate(req.account_id, req.access_secret)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Acesso não autorizado. Verifique os dados da conta.") from exc
    profile = onboarding.configure_account(
        account_id=req.account_id,
        display_name=req.display_name,
        language=req.language,
        timezone=req.timezone,
    )
    greeting = onboarding.build_return_greeting(
        account_id=req.account_id,
        finding="Conta e preferências configuradas com segurança",
        missing="Execução em servidor remoto HTTPS para produção global",
        pending_count=0,
    )
    return {"status": "configured", "profile": profile, "greeting": greeting}


@app.get("/v1/onboarding/{account_id}/profile")
def get_onboarding_profile(account_id: str) -> dict:
    storage.validate_account_id(account_id)
    return {"account_id": account_id, "profile": onboarding.get_profile(account_id)}

# FLASH_AUTO_BOOTSTRAP_ACCOUNT
import os as _flash_os

def _flash_bootstrap_default_account():
    acc_id = _flash_os.getenv("FLASH_DEFAULT_ACCOUNT_ID", "").strip()
    acc_secret = _flash_os.getenv("FLASH_DEFAULT_ACCOUNT_SECRET", "").strip()
    acc_plan = _flash_os.getenv("FLASH_DEFAULT_PLAN", "starter").strip() or "starter"
    if acc_id and acc_secret and "gateway" in globals():
        try:
            gateway.authenticate(acc_id, acc_secret)
        except Exception:
            try:
                if hasattr(gateway, "create_account"):
                    gateway.create_account(account_id=acc_id, access_secret=acc_secret, plan=acc_plan)
                elif hasattr(gateway, "register_account"):
                    gateway.register_account(acc_id, acc_secret, acc_plan)
            except Exception:
                pass

_flash_bootstrap_default_account()


class CheckoutSessionRequest(BaseModel):
    account_id: str
    access_secret: str
    plan_code: str
    success_url: str = "http://127.0.0.1:8001/?billing=success"
    cancel_url: str = "http://127.0.0.1:8001/?billing=cancel"


def _stripe_price_for_plan(plan_code: str) -> str:
    code = plan_code.strip().lower()
    env_map = {
        "pro": "STRIPE_PRICE_PRO",
        "scale": "STRIPE_PRICE_SCALE",
        "enterprise_global": "STRIPE_PRICE_ENTERPRISE_GLOBAL",
    }
    env_key = env_map.get(code)
    if not env_key:
        raise HTTPException(status_code=400, detail=f"Plano pago não suportado para checkout: '{plan_code}'.")
    price_id = os.getenv(env_key, "").strip()
    if not price_id:
        raise HTTPException(
            status_code=503,
            detail=f"Checkout indisponível: configure {env_key} no ambiente com um Price ID real do Stripe.",
        )
    return price_id


def _verify_stripe_signature(payload_bytes: bytes, sig_header: str, webhook_secret: str) -> bool:
    if not sig_header or not webhook_secret:
        return False
    parts = {}
    for item in sig_header.split(","):
        if "=" in item:
            k, v = item.strip().split("=", 1)
            parts.setdefault(k, []).append(v)
    ts_list = parts.get("t", [])
    v1_list = parts.get("v1", [])
    if not ts_list or not v1_list:
        return False
    try:
        ts = int(ts_list[0])
    except ValueError:
        return False
    if abs(int(time.time()) - ts) > 300:
        return False
    signed_payload = f"{ts}.".encode("utf-8") + payload_bytes
    expected = hmac.new(webhook_secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, cand) for cand in v1_list)


@app.post("/v1/billing/checkout-session")
def create_billing_checkout_session(req: CheckoutSessionRequest) -> dict[str, Any]:
    storage.validate_account_id(req.account_id)
    try:
        acc = gateway.authenticate(req.account_id, req.access_secret)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Acesso não autorizado. Verifique os dados da conta.") from exc

    plan_code = req.plan_code.strip().lower()
    if plan_code == "starter":
        raise HTTPException(status_code=400, detail="O plano starter é gratuito e não exige checkout.")

    stripe_key = os.getenv("STRIPE_SECRET_KEY", "").strip()
    if not stripe_key:
        raise HTTPException(
            status_code=503,
            detail="Gateway de pagamento real não configurado: defina STRIPE_SECRET_KEY no ambiente.",
        )

    price_id = _stripe_price_for_plan(plan_code)
    form_data = urllib.parse.urlencode({
        "mode": "subscription",
        "success_url": req.success_url,
        "cancel_url": req.cancel_url,
        "client_reference_id": acc.account_id,
        "customer_email": acc.account_id if "@" in acc.account_id else "",
        "line_items[0][price]": price_id,
        "line_items[0][quantity]": "1",
        "metadata[account_id]": acc.account_id,
        "metadata[plan_code]": plan_code,
    }).encode("utf-8")

    request = urllib.request.Request(
        "https://api.stripe.com/v1/checkout/sessions",
        data=form_data,
        headers={
            "Authorization": f"Bearer {stripe_key}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Falha ao criar sessão de checkout no Stripe: {exc}") from exc

    return {
        "status": "checkout_created",
        "session_id": body.get("id"),
        "checkout_url": body.get("url"),
        "plan_code": plan_code,
    }


@app.post("/v1/billing/webhook")
async def stripe_billing_webhook(request: Request) -> dict[str, Any]:
    webhook_secret = os.getenv("STRIPE_WEBHOOK_SECRET", "").strip()
    if not webhook_secret:
        raise HTTPException(status_code=503, detail="STRIPE_WEBHOOK_SECRET não configurado no servidor.")

    raw_body = await request.body()
    sig_header = request.headers.get("Stripe-Signature", "")
    if not _verify_stripe_signature(raw_body, sig_header, webhook_secret):
        raise HTTPException(status_code=400, detail="Assinatura de webhook inválida.")

    event = json.loads(raw_body.decode("utf-8"))
    event_type = event.get("type", "")
    obj = (event.get("data") or {}).get("object") or {}
    meta = obj.get("metadata") or {}

    account_id = (meta.get("account_id") or obj.get("client_reference_id") or "").strip()
    plan_code = (meta.get("plan_code") or "").strip().lower()

    if event_type in {"checkout.session.completed", "invoice.paid"} and account_id and plan_code:
        storage.validate_account_id(account_id)
        if plan_code in COMMERCIAL_PLANS:
            gateway.upgrade_plan(account_id, plan_code)
        try:
            guard.set_plan(account_id, plan_code)
        except Exception:
            pass
        return {"received": True, "activated_plan": plan_code, "account_id": account_id}

    return {"received": True, "ignored_event": event_type}
