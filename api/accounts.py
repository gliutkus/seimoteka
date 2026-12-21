"""Accounts: sign-in with a code sent by email or with Google, Microsoft or
Facebook, and the few questions anyone may ask before signing in.

There are no passwords. An account is an id, an email address when one is
proven, and the providers' ids for the person. It is never linked to a
conversation: the database does not record which account asked what.

Reading the record needs no account; only asking does, after FREE_QUESTIONS
(default 3; 0 turns the limit off). They are counted per browser, by a random
cookie set with the first question. Clearing cookies starts the count again, so
FREE_PER_ADDRESS_PER_DAY caps the free questions of one IP address, in memory.
The operator's own account, whose address is in ADMIN_EMAILS, has no limits and
sees the statistics (api/stats.py). With no sign-in method configured (a local
copy) there is no limit: nobody could get past it.
"""

import base64
import hashlib
import json
import os
import re
import secrets
import smtplib
import sys
import time
from dataclasses import dataclass
from typing import Annotated, Literal, NamedTuple
from urllib.parse import urlencode
from uuid import UUID

import psycopg
import requests
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from . import counters, limits, mail

FREE_QUESTIONS = limits._env_int("FREE_QUESTIONS", 3)
FREE_PER_ADDRESS_PER_DAY = limits._env_int("FREE_PER_ADDRESS_PER_DAY", 15)
# Proven addresses, separated by commas. They are never shown to anyone.
ADMIN_EMAILS = {
    e.strip().lower() for e in os.getenv("ADMIN_EMAILS", "").split(",") if e.strip()
}
# Where the browser sees the app: the providers send people back to it. Never
# taken from the request, whose Host header the client chooses.
PUBLIC_URL = os.getenv("PUBLIC_URL", "http://127.0.0.1:5173").rstrip("/")

SESSION, VISITOR, OAUTH = "seimoteka_session", "seimoteka_visitor", "seimoteka_oauth"
DAY = 86_400
SESSION_DAYS = 60
VISITOR_DAYS = 365
CODE_MINUTES = 10
CODE_ATTEMPTS = 5
# The address pattern of HTML's <input type=email>, with a dot in the domain: one
# address, nothing that could add a recipient or a header.
EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")

free = limits.Window(FREE_PER_ADDRESS_PER_DAY, span=DAY)
codes_by_address = limits.Window(10)
codes_by_email = limits.Window(5)
verify_by_address = limits.Window(60)


# ------------------------------------------------------------------ providers


@dataclass(frozen=True)
class Provider:
    authorize: str
    token: str
    issuer: str  # {tid}: the token's own tenant id (Microsoft)
    # Whether an email it calls verified can be trusted to find an account.
    # Microsoft's can be set by a tenant's administrator to anyone's address, and
    # Facebook does not say, so theirs is not used.
    vouches_for_email: bool = False


PROVIDERS = {
    "google": Provider(
        "https://accounts.google.com/o/oauth2/v2/auth",
        "https://oauth2.googleapis.com/token",
        "https://accounts.google.com",
        vouches_for_email=True,
    ),
    "microsoft": Provider(
        "https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
        "https://login.microsoftonline.com/common/oauth2/v2.0/token",
        "https://login.microsoftonline.com/{tid}/v2.0",
    ),
    "facebook": Provider(
        "https://www.facebook.com/dialog/oauth",
        "https://graph.facebook.com/oauth/access_token",
        "https://www.facebook.com",
    ),
}


def credentials(name: str) -> tuple[str, str] | None:
    """A provider's client id and secret (GOOGLE_CLIENT_ID, …), if both are set."""
    client = os.getenv(f"{name.upper()}_CLIENT_ID")
    secret = os.getenv(f"{name.upper()}_CLIENT_SECRET")
    return (client, secret) if client and secret else None


def configured() -> list[str]:
    return [name for name in PROVIDERS if credentials(name)]


def callback_url(name: str) -> str:
    return f"{PUBLIC_URL}/api/auth/{name}/callback"


def claims_of(name: str, id_token: str, nonce: str) -> dict:
    """The claims of an ID token. It came straight from the provider's token
    endpoint over TLS, which OpenID Connect Core 3.1.3.7 accepts in place of
    checking its signature; who it is from, for and when is checked here."""
    if not isinstance(id_token, str) or id_token.count(".") < 2:
        raise ValueError("malformed ID token")
    payload = id_token.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    if not isinstance(claims, dict):
        raise ValueError("malformed ID token payload")
    client_id = credentials(name)[0]
    expected_iss = PROVIDERS[name].issuer.replace("{tid}", str(claims.get("tid")))
    if claims.get("iss") != expected_iss:
        raise ValueError("unexpected iss in the ID token")
    aud = claims.get("aud")
    aud_ok = aud == client_id or (
        isinstance(aud, list) and client_id in aud and claims.get("azp") == client_id
    )
    if not aud_ok:
        raise ValueError("unexpected aud in the ID token")
    if claims.get("nonce") != nonce:
        raise ValueError("unexpected nonce in the ID token")
    try:
        exp = float(claims["exp"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("the ID token has no valid expiry") from exc
    if exp < time.time() or not claims.get("sub"):
        raise ValueError("the ID token has expired or names nobody")
    return claims


def exchange(name: str, code: str, verifier: str) -> str:
    """The ID token for an authorization code."""
    client, secret = credentials(name)
    response = requests.post(
        PROVIDERS[name].token,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client,
            "client_secret": secret,
            "redirect_uri": callback_url(name),
            "code_verifier": verifier,
        },
        timeout=10,
    )
    response.raise_for_status()
    return response.json()["id_token"]


# ------------------------------------------------------------------ storage


def digest(*parts: str) -> bytes:
    return hashlib.sha256(":".join(parts).encode()).digest()


def user_by_email(conn, email: str) -> UUID:
    """The account with this proven address, made now if there is none."""
    return conn.execute(
        "INSERT INTO users (email) VALUES (%s) "
        "ON CONFLICT (email) DO UPDATE SET email = excluded.email RETURNING id",
        (email,),
    ).fetchone()[0]


def user_by_identity(conn, name: str, claims: dict) -> UUID:
    """The account of a provider's person. A new one joins the account that
    already has their address, if the provider vouches for the address."""
    find = "SELECT user_id FROM user_identities WHERE provider = %s AND subject = %s"
    key = (name, str(claims["sub"]))
    with conn.transaction():
        # Two first sign-ins at once would each make an account.
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (":".join(key),)
        )
        if known := conn.execute(find, key).fetchone():
            return known[0]
        email = str(claims.get("email") or "").lower()
        proven = (
            PROVIDERS[name].vouches_for_email
            and claims.get("email_verified") is True
            and EMAIL.fullmatch(email)
        )
        if proven:
            user = user_by_email(conn, email)
        else:
            user = conn.execute(
                "INSERT INTO users DEFAULT VALUES RETURNING id"
            ).fetchone()[0]
        conn.execute("INSERT INTO user_identities VALUES (%s, %s, %s)", (*key, user))
        return user


class SessionAccount(NamedTuple):
    id: UUID
    email: str | None
    is_reviewer: bool


def signed_in(conn, token: str | None) -> SessionAccount | None:
    """The session's account: its id, address and reviewer flag."""
    if not token:
        return None
    row = conn.execute(
        "SELECT u.id, u.email, u.is_reviewer FROM user_sessions s "
        "JOIN users u ON u.id = s.user_id "
        "WHERE s.token_hash = %s AND s.expires_at > now()",
        (digest(token),),
    ).fetchone()
    return SessionAccount(*row) if row else None


def is_admin(conn, token: str | None) -> bool:
    """Whether the session is the operator's. An account's address is always a
    proven one, so nobody can claim theirs."""
    user = signed_in(conn, token)
    return user is not None and user.email in ADMIN_EMAILS


# ------------------------------------------------------------------ cookies


def set_cookie(response: Response, name: str, value: str, seconds: int, path="/"):
    # Lax: sent when a provider redirects back, never with another site's POST.
    response.set_cookie(
        name,
        value,
        max_age=seconds,
        path=path,
        httponly=True,
        samesite="lax",
        secure=PUBLIC_URL.startswith("https://"),
    )


def clear_cookie(response: Response, name: str, path: str = "/"):
    response.delete_cookie(
        name,
        path=path,
        httponly=True,
        samesite="lax",
        secure=PUBLIC_URL.startswith("https://"),
    )


def start_session(conn, response: Response, user: UUID) -> None:
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO user_sessions VALUES (%s, %s, now() + make_interval(days => %s))",
        (digest(token), user, SESSION_DAYS),
    )
    set_cookie(response, SESSION, token, SESSION_DAYS * DAY)


LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def local_admin(request: Request) -> str | None:
    """The operator's address when LOCAL_ADMIN=1 signs them in without a code.

    Only for a browser on this computer that asks a local address directly. The
    public server never sets it (deploy/compose.yml), and there the site's address
    is https and its requests come through a proxy: each is enough to refuse."""
    if os.getenv("LOCAL_ADMIN") != "1" or not ADMIN_EMAILS:
        return None
    direct = not {"forwarded", "x-forwarded-for"} & set(request.headers.keys())
    peer = request.client.host if request.client else ""
    local = peer in LOOPBACK and request.url.hostname in LOOPBACK
    if not (direct and local and PUBLIC_URL.startswith("http://")):
        return None
    return min(ADMIN_EMAILS)


# ------------------------------------------------------------------ free questions


def limited() -> bool:
    return FREE_QUESTIONS > 0 and (mail.available() or bool(configured()))


def used(conn, visitor: str | None) -> int:
    if not visitor:
        return 0
    row = conn.execute(
        "SELECT questions FROM visitors WHERE token_hash = %s", (digest(visitor),)
    ).fetchone()
    return row[0] if row else 0


def take_free_question(
    conn, response: Response, visitor: str | None, address: str
) -> str:
    """Count a question against the visitor's free ones, or refuse it with 401
    "sign_in". One statement counts and checks, so questions asked at the same
    moment cannot share the last one. Returns the visitor's token."""
    if used(conn, visitor) >= FREE_QUESTIONS or free.take(address) is not None:
        limits.refuse(401, "sign_in")
    visitor = visitor or secrets.token_urlsafe(32)
    counted = conn.execute(
        "INSERT INTO visitors AS v (token_hash, questions) VALUES (%s, 1) "
        "ON CONFLICT (token_hash) DO UPDATE "
        "SET questions = v.questions + 1, last_at = now() "
        "WHERE v.questions < %s RETURNING questions",
        (digest(visitor), FREE_QUESTIONS),
    ).fetchone()
    if counted is None:
        free.refund(address)
        limits.refuse(401, "sign_in")
    set_cookie(response, VISITOR, visitor, VISITOR_DAYS * DAY)
    return visitor


def give_back(conn, visitor: str | None, address: str | None = None) -> None:
    """A question that failed does not use up a free one."""
    if visitor:
        conn.execute(
            "UPDATE visitors SET questions = questions - 1 "
            "WHERE token_hash = %s AND questions > 0",
            (digest(visitor),),
        )
        if address:
            free.refund(address)


# ------------------------------------------------------------------ routes


class Account(BaseModel):
    signed_in: bool
    is_admin: bool
    is_reviewer: bool
    email: str | None
    free_questions: int | None = Field(
        description="How many anyone may ask without an account; null: no limit."
    )
    free_left: int | None = Field(
        description="How many this browser has left; null when there is no limit."
    )
    providers: list[Literal["google", "microsoft", "facebook"]]
    email_codes: bool = Field(description="Whether a code can be sent by email.")


class ReviewerChange(BaseModel):
    email: str = Field(max_length=254)
    enabled: bool


class CodeRequest(BaseModel):
    email: str = Field(max_length=254)
    lang: Literal["lt", "en"] = "lt"


class CodeSent(BaseModel):
    token: str = Field(description="Sent back with the code.")


class CodeEntry(BaseModel):
    token: str = Field(max_length=100)
    code: str = Field(pattern=r"^[0-9]{6}$")


def router(connection, address) -> APIRouter:
    """The routes, with the app's connection dependency and client address."""
    Conn = Annotated[psycopg.Connection, Depends(connection)]
    Session = Annotated[str | None, Cookie(alias=SESSION, include_in_schema=False)]
    Visitor = Annotated[str | None, Cookie(alias=VISITOR, include_in_schema=False)]
    api = APIRouter(prefix="/api")

    @api.get("/me")
    def me(
        conn: Conn,
        request: Request,
        response: Response,
        session: Session = None,
        visitor: Visitor = None,
    ) -> Account:
        """Who is signed in, how to sign in, and the free questions left."""
        response.headers["Cache-Control"] = "no-store"
        user = signed_in(conn, session)
        if user is None and (email := local_admin(request)):
            user = SessionAccount(user_by_email(conn, email), email, False)
            start_session(conn, response, user.id)
        limit = not user and limited()
        left = max(0, FREE_QUESTIONS - used(conn, visitor)) if limit else None
        return Account(
            signed_in=user is not None,
            is_admin=user is not None and user.email in ADMIN_EMAILS,
            is_reviewer=bool(user and user.is_reviewer),
            email=user.email if user else None,
            free_questions=FREE_QUESTIONS if limited() else None,
            free_left=left,
            providers=configured(),
            email_codes=mail.available(),
        )

    @api.get("/admin/reviewers")
    def reviewers(conn: Conn, response: Response, session: Session = None) -> list[str]:
        if not is_admin(conn, session):
            raise HTTPException(403, "admin_only")
        response.headers["Cache-Control"] = "no-store"
        return [
            row[0]
            for row in conn.execute(
                "SELECT email FROM users WHERE is_reviewer "
                "AND email IS NOT NULL ORDER BY email"
            )
        ]

    @api.post("/admin/reviewers", status_code=204)
    def set_reviewer(change: ReviewerChange, conn: Conn, session: Session = None):
        if not is_admin(conn, session):
            raise HTTPException(403, "admin_only")
        email = change.email.strip().lower()
        if change.enabled and email in ADMIN_EMAILS:
            raise HTTPException(409, "already_admin")
        if not conn.execute(
            "UPDATE users SET is_reviewer = %s WHERE email = %s",
            (change.enabled, email),
        ).rowcount:
            raise HTTPException(404, "unknown_account")

    @api.delete("/me", status_code=204)
    def delete_account(conn: Conn, response: Response, session: Session = None):
        """Delete the account, its sessions and its links to providers."""
        user = signed_in(conn, session)
        if user is None:
            raise HTTPException(401, "sign_in")
        with conn.transaction():
            conn.execute("DELETE FROM login_codes WHERE email = %s", (user.email,))
            conn.execute("DELETE FROM users WHERE id = %s", (user.id,))
        clear_cookie(response, SESSION)

    @api.post("/auth/logout", status_code=204)
    def logout(conn: Conn, response: Response, session: Session = None):
        if session:
            conn.execute(
                "DELETE FROM user_sessions WHERE token_hash = %s", (digest(session),)
            )
        clear_cookie(response, SESSION)

    @api.post("/auth/code")
    def send_code(ask: CodeRequest, conn: Conn, request: Request) -> CodeSent:
        """Email a six-digit code. The same answer whether or not the address has
        an account: the first sign-in makes one."""
        if not mail.available():
            raise HTTPException(404, "No sign-in by email here.")
        email = ask.email.strip().lower()
        if not EMAIL.fullmatch(email):
            raise HTTPException(422, "bad_email")
        addr = address(request)
        wait = codes_by_address.take(addr)
        if wait is not None:
            limits.refuse(429, "too_many_codes", wait)
        wait = codes_by_email.take(email)
        if wait is not None:
            codes_by_address.refund(addr)
            limits.refuse(429, "too_many_codes", wait)
        token, code = secrets.token_urlsafe(32), f"{secrets.randbelow(10**6):06d}"
        token_hash = digest(token)
        conn.execute(
            "INSERT INTO login_codes (token_hash, email, code_hash, expires_at) "
            "VALUES (%s, %s, %s, now() + make_interval(mins => %s))",
            (token_hash, email, digest(token, code), CODE_MINUTES),
        )
        try:
            mail.send_code(email, code, ask.lang, CODE_MINUTES)
        except (OSError, smtplib.SMTPException) as exc:
            conn.execute("DELETE FROM login_codes WHERE token_hash = %s", (token_hash,))
            codes_by_address.refund(addr)
            codes_by_email.refund(email)
            print(f"sign-in email not sent: {type(exc).__name__}", file=sys.stderr)
            raise HTTPException(502, "email_failed") from exc
        counters.add(conn, "signin", "code_sent")
        return CodeSent(token=token)

    @api.post("/auth/code/verify", status_code=204)
    def verify_code(entry: CodeEntry, conn: Conn, request: Request, response: Response):
        """Sign in with the code. It works once, for CODE_MINUTES, and stops after
        CODE_ATTEMPTS wrong tries; each try is counted before it is compared."""
        wait = verify_by_address.take(address(request))
        if wait is not None:
            limits.refuse(429, "too_many_codes", wait)
        row = conn.execute(
            "UPDATE login_codes SET attempts = attempts + 1 WHERE token_hash = %s "
            "AND attempts < %s AND expires_at > now() RETURNING email, code_hash",
            (digest(entry.token), CODE_ATTEMPTS),
        ).fetchone()
        if row is None:
            raise HTTPException(400, "code_expired")
        email, expected = row
        if not secrets.compare_digest(bytes(expected), digest(entry.token, entry.code)):
            raise HTTPException(400, "wrong_code")
        with conn.transaction():
            spent = conn.execute(
                "DELETE FROM login_codes WHERE token_hash = %s", (digest(entry.token),)
            ).rowcount
            if not spent:  # the same code, sent twice at once
                raise HTTPException(400, "code_expired")
            start_session(conn, response, user_by_email(conn, email))
        counters.add(conn, "signin", "email")

    @api.get("/auth/{name}", status_code=303, response_class=RedirectResponse)
    def to_provider(name: str, c: UUID | None = None) -> RedirectResponse:
        """Off to the provider. `c` is the conversation to come back to."""
        keys = credentials(name) if name in PROVIDERS else None
        if keys is None:
            raise HTTPException(404, "No such sign-in.")
        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        challenge = base64.urlsafe_b64encode(digest(verifier)).rstrip(b"=").decode()
        query = {
            "response_type": "code",
            "client_id": keys[0],
            "redirect_uri": callback_url(name),
            "scope": "openid email" if PROVIDERS[name].vouches_for_email else "openid",
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        response = RedirectResponse(
            f"{PROVIDERS[name].authorize}?{urlencode(query)}", 303
        )
        kept = "|".join((name, state, nonce, verifier, str(c or "")))
        set_cookie(response, OAUTH, kept, 600, path="/api/auth")
        return response

    @api.get("/auth/{name}/callback", status_code=303, response_class=RedirectResponse)
    def from_provider(
        name: str,
        conn: Conn,
        state: str = "",
        code: str = "",
        kept: Annotated[
            str | None, Cookie(alias=OAUTH, include_in_schema=False)
        ] = None,
    ) -> RedirectResponse:
        """Back from the provider: sign in, and go to where the person was."""
        parts = (kept or "").split("|")
        back = {}
        ok = False
        if len(parts) == 5 and name in PROVIDERS and credentials(name):
            started, expected, nonce, verifier, conversation = parts
            if conversation:
                back["c"] = conversation
            ok = started == name and secrets.compare_digest(
                state.encode(), expected.encode()
            )
        user = None
        if ok and code:
            try:
                claims = claims_of(name, exchange(name, code, verifier), nonce)
                user = user_by_identity(conn, name, claims)
            except (
                requests.RequestException,
                ValueError,
                LookupError,
                TypeError,
            ) as exc:
                print(f"{name} sign-in: {type(exc).__name__}", file=sys.stderr)
        if user is None:  # refused, cancelled or expired
            back["signin"] = "failed"
        target = f"{PUBLIC_URL}/?{urlencode(back)}" if back else f"{PUBLIC_URL}/"
        response = RedirectResponse(target, 303)
        if user is not None:
            start_session(conn, response, user)
            counters.add(conn, "signin", name)
        clear_cookie(response, OAUTH, path="/api/auth")
        return response

    return api
