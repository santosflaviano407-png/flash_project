from __future__ import annotations

import os
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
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


@app.post("/v1/dispatch")
def dispatch_goal(req: DispatchGoalRequest) -> dict[str, Any]:
    try:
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
    try:
        updated = guard.set_plan(req.account_id, req.tier)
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
    acc_plan = _flash_os.getenv("FLASH_DEFAULT_PLAN", "pro").strip() or "pro"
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
