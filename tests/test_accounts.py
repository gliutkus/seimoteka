"""Free questions, sign-in by emailed code and through a provider."""

import base64
import json
import time
from urllib.parse import parse_qs, urlsplit

import pytest

pytest.importorskip("fastapi")

from test_agent import db  # noqa: E402, F401
from test_api import (  # noqa: E402, F401
    QUESTION,
    ask,
    client,
    new_conversation,
)

from api import accounts, limits, mail  # noqa: E402
from api import app as api  # noqa: E402

EMAIL = "Jonas@Example.lt"


@pytest.fixture
def site(client, monkeypatch):  # noqa: F811
    """The API with sign-in by email and Google on, and emails kept in a list."""
    for name, limit, span in (
        ("free", 100, accounts.DAY),
        ("codes_by_address", 100, limits.HOUR),
        ("codes_by_email", 100, limits.HOUR),
        ("verify_by_address", 100, limits.HOUR),
    ):
        monkeypatch.setattr(accounts, name, limits.Window(limit, span=span))
    monkeypatch.setattr(accounts, "FREE_QUESTIONS", 3)
    monkeypatch.setenv("SMTP_HOST", "smtp.invalid")
    monkeypatch.delenv("MAIL_TO_LOG", raising=False)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-1")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret-1")
    for name in ("MICROSOFT", "FACEBOOK"):
        monkeypatch.delenv(f"{name}_CLIENT_ID", raising=False)
    client.sent = []
    monkeypatch.setattr(mail, "send_code", lambda *args: client.sent.append(args))
    store = client.db
    store.execute("DROP TABLE user_sessions")
    store.execute("CREATE TABLE users (LIKE public.users INCLUDING ALL)")
    for table in ("user_sessions", "user_identities"):  # LIKE copies no foreign key
        store.execute(f"CREATE TABLE {table} (LIKE public.{table} INCLUDING ALL)")
        store.execute(
            f"ALTER TABLE {table} ADD FOREIGN KEY (user_id) "
            "REFERENCES users (id) ON DELETE CASCADE"
        )
    return client


def post(site, conversation):
    url = f"/api/conversations/{conversation}/turns"
    return site.post(url, json={"question": QUESTION})


def sign_in(site, email=EMAIL):
    token = site.post("/api/auth/code", json={"email": email}).json()["token"]
    code = site.sent[-1][1]
    entry = {"token": token, "code": code}
    assert site.post("/api/auth/code/verify", json=entry).status_code == 204


def count(site, table):
    return site.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_the_fourth_question_needs_an_account(site):
    conversation = new_conversation(site)
    assert site.get("/api/me").json()["free_left"] == 3
    for left in (2, 1, 0):
        ask(site, conversation)
        assert site.get("/api/me").json()["free_left"] == left
    refused = post(site, conversation)
    assert (refused.status_code, refused.json()["detail"]) == (401, "sign_in")
    # Another conversation does not start the count again.
    assert post(site, new_conversation(site)).status_code == 401
    assert len(site.seen) == 3
    # Reading stays open, and so does what was answered.
    assert site.get(f"/api/conversations/{conversation}").status_code == 200

    sign_in(site)
    ask(site, conversation)
    assert site.get("/api/me").json() == {
        "signed_in": True,
        "is_admin": False,
        "is_reviewer": False,
        "email": "jonas@example.lt",
        "free_questions": 3,
        "free_left": None,
        "providers": ["google"],
        "email_codes": True,
    }
    assert site.post("/api/auth/logout").status_code == 204
    assert post(site, conversation).status_code == 401
    assert count(site, "user_sessions") == 0


def test_a_failed_or_refused_question_uses_up_nothing(site):
    def broken(conn, history, question, resolved):
        raise RuntimeError("down")
        yield

    api.app.dependency_overrides[api.runner] = lambda: broken
    conversation = new_conversation(site)
    ask(site, conversation)
    url = f"/api/conversations/{conversation}/turns"
    assert site.post(url, json={"question": " "}).status_code == 422
    assert site.get("/api/me").json()["free_left"] == 3


def test_clearing_cookies_runs_into_the_address_limit(site, monkeypatch):
    monkeypatch.setattr(accounts, "free", limits.Window(1, span=accounts.DAY))
    conversation = new_conversation(site)
    ask(site, conversation)
    site.cookies.clear()
    assert post(site, conversation).status_code == 401


def test_no_limit_where_nobody_could_sign_in(site, monkeypatch):
    monkeypatch.delenv("SMTP_HOST")
    monkeypatch.delenv("GOOGLE_CLIENT_ID")
    conversation = new_conversation(site)
    for _ in range(4):
        ask(site, conversation)
    assert site.get("/api/me").json()["free_left"] is None


def test_a_code_works_once_and_signs_in_the_same_account(site):
    token = site.post("/api/auth/code", json={"email": EMAIL}).json()["token"]
    address, code, lang, _minutes = site.sent[0]
    assert (address, lang) == ("jonas@example.lt", "lt")
    entry = {"token": token, "code": code}
    signed = site.post("/api/auth/code/verify", json=entry)
    cookie = signed.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    again = site.post("/api/auth/code/verify", json=entry)
    assert (again.status_code, again.json()["detail"]) == (400, "code_expired")
    sign_in(site, "jonas@example.LT")
    assert count(site, "users") == 1


def test_a_code_stops_after_five_wrong_tries_or_ten_minutes(site):
    token = site.post("/api/auth/code", json={"email": EMAIL}).json()["token"]
    code = site.sent[0][1]
    wrong = f"{(int(code) + 1) % 10**6:06d}"
    for _ in range(5):
        tried = site.post("/api/auth/code/verify", json={"token": token, "code": wrong})
        assert tried.json()["detail"] == "wrong_code"
    right = {"token": token, "code": code}
    assert site.post("/api/auth/code/verify", json=right).status_code == 400

    token = site.post("/api/auth/code", json={"email": EMAIL}).json()["token"]
    site.db.execute("UPDATE login_codes SET expires_at = now() - interval '1 second'")
    late = {"token": token, "code": site.sent[1][1]}
    assert site.post("/api/auth/code/verify", json=late).status_code == 400
    assert count(site, "users") == 0


@pytest.mark.parametrize(
    "email", ["jonas", "a,b@example.lt", "a@b.lt\nBcc: c@d.lt", "a@b.lt, c@d.lt", "a@b"]
)
def test_only_one_plain_address_is_written_to(site, email):
    assert site.post("/api/auth/code", json={"email": email}).status_code == 422
    assert site.sent == []


def test_codes_per_address_are_limited(site, monkeypatch):
    monkeypatch.setattr(accounts, "codes_by_email", limits.Window(1))
    assert site.post("/api/auth/code", json={"email": EMAIL}).status_code == 200
    refused = site.post("/api/auth/code", json={"email": EMAIL.lower()})
    assert (refused.status_code, refused.json()["detail"]) == (429, "too_many_codes")


def test_an_account_can_be_deleted(site):
    sign_in(site)
    assert site.delete("/api/me").status_code == 204
    assert site.get("/api/me").json()["signed_in"] is False
    assert count(site, "users") == count(site, "user_sessions") == 0
    assert site.delete("/api/me").status_code == 401


# ------------------------------------------------------------------ providers


def through_google(site, monkeypatch, start="/api/auth/google", **changes):
    """Go to Google and come back, with a token whose claims can be changed."""
    sent = site.get(start, follow_redirects=False)
    asked = {
        k: v[0] for k, v in parse_qs(urlsplit(sent.headers["location"]).query).items()
    }

    def token_endpoint(url, data, timeout):
        assert url == "https://oauth2.googleapis.com/token"
        assert data["code"] == "the-code"
        challenge = base64.urlsafe_b64encode(accounts.digest(data["code_verifier"]))
        assert challenge.rstrip(b"=").decode() == asked["code_challenge"]
        claims = {
            "iss": "https://accounts.google.com",
            "aud": "client-1",
            "sub": "google-7",
            "exp": time.time() + 60,
            "nonce": asked["nonce"],
            "email": EMAIL,
            "email_verified": True,
            **changes,
        }
        payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode()

        class Reply:
            def raise_for_status(self): ...
            def json(self):
                return {"id_token": f"h.{payload.rstrip('=')}.s"}

        return Reply()

    monkeypatch.setattr(accounts.requests, "post", token_endpoint)
    params = {"state": asked["state"], "code": "the-code"}
    return site.get(
        "/api/auth/google/callback", params=params, follow_redirects=False
    ).headers["location"]


def test_google_returns_to_the_conversation_and_joins_the_email_account(
    site, monkeypatch
):
    sign_in(site)
    site.cookies.clear()
    conversation = new_conversation(site)
    back = through_google(site, monkeypatch, f"/api/auth/google?c={conversation}")
    assert back == f"{accounts.PUBLIC_URL}/?c={conversation}"
    assert site.get("/api/me").json()["email"] == "jonas@example.lt"
    site.cookies.clear()
    # The next time the person is known by Google's id, whatever their address.
    through_google(site, monkeypatch, email="kitas@example.lt")
    assert site.get("/api/me").json()["email"] == "jonas@example.lt"
    assert count(site, "users") == 1


def test_an_unproven_address_never_opens_someone_elses_account(site, monkeypatch):
    sign_in(site)
    site.cookies.clear()
    through_google(site, monkeypatch, email_verified=False)
    me = site.get("/api/me").json()
    assert (me["signed_in"], me["email"]) == (True, None)
    assert count(site, "users") == 2


@pytest.mark.parametrize(
    "claim", [{"aud": "other"}, {"iss": "https://evil"}, {"nonce": "x"}, {"exp": 1}]
)
def test_a_token_meant_for_something_else_is_refused(site, monkeypatch, claim):
    back = through_google(site, monkeypatch, **claim)
    assert back.endswith("/?signin=failed")
    assert site.get("/api/me").json()["signed_in"] is False


def test_a_callback_nobody_started_here_is_refused(site):
    url = "/api/auth/google/callback?state=x&code=y"
    back = site.get(url, follow_redirects=False)
    assert back.headers["location"].endswith("/?signin=failed")
    assert count(site, "users") == 0
    assert site.get("/api/auth/microsoft", follow_redirects=False).status_code == 404


def test_microsoft_tokens_name_their_own_tenant(site, monkeypatch):
    monkeypatch.setenv("MICROSOFT_CLIENT_ID", "m")
    monkeypatch.setenv("MICROSOFT_CLIENT_SECRET", "s")
    claims = {
        "iss": "https://login.microsoftonline.com/t-1/v2.0",
        "tid": "t-1",
        "aud": "m",
        "nonce": "n",
        "sub": "1",
        "exp": time.time() + 60,
    }

    def token(claims):
        return f"h.{base64.urlsafe_b64encode(json.dumps(claims).encode()).decode()}.s"

    assert accounts.claims_of("microsoft", token(claims), "n")["sub"] == "1"
    with pytest.raises(ValueError):
        accounts.claims_of("microsoft", token({**claims, "tid": "t-2"}), "n")


def test_the_email_goes_out_over_tls(monkeypatch):
    calls = []

    class Server:
        def __init__(self, host, port, timeout):
            calls.append((host, port))

        def __enter__(self):
            return self

        def __exit__(self, *_): ...
        def starttls(self, context):
            calls.append("tls")

        def login(self, user, password):
            calls.append((user, password))

        def send_message(self, message):
            calls.append((message["To"], message["Subject"], message.get_content()))

    monkeypatch.setattr(mail.smtplib, "SMTP", Server)
    for key, value in {
        "SMTP_HOST": "smtp.example.lt",
        "SMTP_PORT": "587",
        "SMTP_USER": "u",
        "SMTP_PASSWORD": "p",
        "MAIL_FROM": "Seimoteka <kodas@example.lt>",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("MAIL_TO_LOG", raising=False)
    mail.send_code("jonas@example.lt", "012345", "lt", 10)
    assert calls[:3] == [("smtp.example.lt", 587), "tls", ("u", "p")]
    to, subject, body = calls[3]
    assert to == "jonas@example.lt"
    assert "012345" in subject and "012345" in body


def test_the_operator_is_signed_in_on_their_own_computer_only(site, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(accounts, "ADMIN_EMAILS", {"jonas@example.lt"})
    monkeypatch.setattr(accounts, "PUBLIC_URL", "http://127.0.0.1:5173")

    def me(base="http://localhost:8000", peer="127.0.0.1", **headers):
        browser = TestClient(site.app, base_url=base, client=(peer, 5000))
        found = browser.get("/api/me", headers=headers).json()
        # The session is a real one: the next request is the operator's too.
        assert browser.get("/api/admin/reviewers").status_code == (
            200 if found["is_admin"] else 403
        )
        return found["is_admin"]

    monkeypatch.delenv("LOCAL_ADMIN", raising=False)
    assert not me()
    monkeypatch.setenv("LOCAL_ADMIN", "1")
    assert me() and me("http://127.0.0.1:5173")
    assert not me(peer="192.168.1.5")
    assert not me("http://seimoteka.lt")
    assert not me(**{"X-Forwarded-For": "127.0.0.1"})
    monkeypatch.setattr(accounts, "PUBLIC_URL", "https://seimoteka.lt")
    assert not me()
