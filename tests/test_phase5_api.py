from fastapi.testclient import TestClient
from uuid import uuid4

from api.server import app


def test_phase5_http_api_end_to_end() -> None:
    client = TestClient(app)
    acc_id = f"acc_api_{uuid4().hex[:8]}"
    secret = "chave_api_segura_99"

    # 1. Health check
    r_health = client.get("/v1/health")
    assert r_health.status_code == 200
    assert r_health.json()["android_native_ready"] is True

    # 2. Registo de conta + upgrade para FLASH Creator
    r_reg = client.post(
        "/v1/accounts/register",
        json={
            "account_id": acc_id,
            "display_name": "Utilizador API",
            "access_secret": secret,
            "plan_code": "starter",
            "preferred_language": "kea",
        },
    )
    assert r_reg.status_code == 200

    r_up = client.post(
        "/v1/accounts/upgrade",
        json={"account_id": acc_id, "access_secret": secret, "new_plan_code": "flash_creator"},
    )
    assert r_up.status_code == 200
    assert r_up.json()["presence"]["creator_edition"] is True

    # 3. Publicar skill via endpoint FLASH Creator
    r_skill = client.post(
        "/v1/creator/skills",
        json={
            "account_id": acc_id,
            "access_secret": secret,
            "skill_name": "dobro",
            "description": "Calcula o dobro de um número",
            "code": "def run(payload):\n    return int(payload.get('n', 0)) * 2\n",
            "test_expression": "run({'n': 21}) == 42",
        },
    )
    assert r_skill.status_code == 200
    assert r_skill.json()["evolution"]["status"] == "promoted"

    # 4. Dispatch multimodal e consulta de presença
    r_disp = client.post(
        "/v1/dispatch",
        json={
            "account_id": acc_id,
            "access_secret": secret,
            "goal_title": "Teste end-to-end HTTP",
            "modality": "text",
            "content": "Bon dia FLASH, nha sistema sta pruntu!",
        },
    )
    assert r_disp.status_code == 200
    body = r_disp.json()
    assert body["plan_status"] == "completed"
    assert body["language"] == "kea"
    assert body["presence"]["avatar_mode"] == "verified"

    print("TEST_PHASE5_PASSED: API HTTP FastAPI, FLASH Creator, dispatch e presença validados.")


if __name__ == "__main__":
    test_phase5_http_api_end_to_end()
