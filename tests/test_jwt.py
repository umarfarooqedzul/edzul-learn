import jwt
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from tests.conftest import token as _token


def test_health():
    client = TestClient(app)
    assert client.get("/v1/health").json()["status"] == "ok"


def test_whoami_requires_x_header_when_oidc_on():
    client = TestClient(app)
    token = _token()
    denied = client.get("/v1/whoami", headers={"Authorization": f"Bearer {token}"})
    assert denied.status_code == 401
    ok = client.get("/v1/whoami", headers={"X-EdZul-Authorization": f"Bearer {token}"})
    assert ok.status_code == 200
    assert ok.json() == {"userId": "u1", "userType": "staff", "tenantId": "t1"}


def test_authorization_allowed_when_oidc_off(monkeypatch):
    monkeypatch.setattr(settings, "learn_require_oidc", False)
    client = TestClient(app)
    token = _token()
    ok = client.get("/v1/whoami", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200


def test_rejects_wrong_secret():
    client = TestClient(app)
    bad = jwt.encode({"userId": "u1", "userType": "staff"}, "other", algorithm="HS256")
    res = client.get("/v1/whoami", headers={"X-EdZul-Authorization": f"Bearer {bad}"})
    assert res.status_code == 401


def test_rejects_alg_none():
    import base64
    import json

    def b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    none = (
        b64(b'{"alg":"none","typ":"JWT"}')
        + "."
        + b64(json.dumps({"userId": "u1", "userType": "staff", "tenantId": "t1"}).encode())
        + "."
    )
    client = TestClient(app)
    res = client.get("/v1/whoami", headers={"X-EdZul-Authorization": f"Bearer {none}"})
    assert res.status_code == 401


def test_ask_requires_tenant():
    client = TestClient(app)
    company = _token(userType="company", tenantId=None)
    res = client.post(
        "/v1/ask",
        json={"question": "Explain photosynthesis"},
        headers={"X-EdZul-Authorization": f"Bearer {company}"},
    )
    assert res.status_code == 403
    staff = _token()
    res = client.post(
        "/v1/ask",
        json={"question": "hello"},
        headers={"X-EdZul-Authorization": f"Bearer {staff}"},
    )
    assert res.status_code == 200
    assert res.json()["action"] == "answer"
    assert "Learn" in res.json()["summary"]
