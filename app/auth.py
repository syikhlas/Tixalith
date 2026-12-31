"""Authentication and organization membership for Tixalith."""
import hashlib
import os
import secrets
import time
from typing import Literal
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, HTTPException, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, model_validator
from sqlalchemy import Column, ForeignKey, Integer, MetaData, Table, Text, select
from sqlalchemy.exc import IntegrityError

metadata = MetaData()
organizations = Table(
    "organizations", metadata,
    Column("id", Text, primary_key=True),
    Column("name", Text, nullable=False),
)
users = Table(
    "users", metadata,
    Column("id", Text, primary_key=True),
    Column("org_id", ForeignKey("organizations.id"), nullable=False),
    Column("email", Text, nullable=False, unique=True),
    Column("password_hash", Text, nullable=False),
    Column("role", Text, nullable=False),
)
invites = Table(
    "invites", metadata,
    Column("digest", Text, primary_key=True),
    Column("org_id", ForeignKey("organizations.id"), nullable=False),
    Column("role", Text, nullable=False),
    Column("expires", Integer, nullable=False),
)
hasher = PasswordHasher()
bearer = HTTPBearer(auto_error=False)
TTL = 1800


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: SecretStr = Field(min_length=15, max_length=256)


class Registration(Credentials):
    organization: str | None = Field(default=None, min_length=1, max_length=120)
    invite: SecretStr | None = Field(default=None, min_length=32, max_length=128)

    @model_validator(mode="after")
    def validate_membership(self):
        if (self.organization is None) == (self.invite is None):
            raise ValueError("Supply either organization or invite")
        if self.organization is not None and not self.organization.strip():
            raise ValueError("Organization must contain text")
        return self


class Invitation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["agent", "viewer", "reviewer"]


class Member(BaseModel):
    id: str
    email: str
    org_id: str
    role: Literal["admin", "agent", "viewer", "reviewer"]
    revision: str | None = Field(default=None, exclude=True)


def digest(code):
    return hashlib.sha256(code.encode()).hexdigest()


def install_auth(api, engine, cache, revisions):
    secret = os.getenv("TIXALITH_JWT_SECRET") or secrets.token_urlsafe(48)
    if len(secret.encode()) < 32:
        raise ValueError("TIXALITH_JWT_SECRET must contain at least 32 bytes")
    dummy = hasher.hash(secrets.token_urlsafe(32))

    @api.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        # Strip raw input and context, including invalid passwords and invites.
        errors = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": errors})

    @api.post("/auth/register", status_code=201,
              dependencies=[Depends(cache.throttle("register", 10))])
    def register(data: Registration) -> Member:
        email = data.email.casefold()
        password_hash = hasher.hash(data.password.get_secret_value())
        try:
            with engine.begin() as conn:
                if data.invite is None:
                    org_id, role = str(uuid4()), "admin"
                    conn.execute(organizations.insert().values(id=org_id, name=data.organization.strip()))
                else:
                    query = invites.delete().where(
                        invites.c.digest == digest(data.invite.get_secret_value()),
                        invites.c.expires > int(time.time()),
                    ).returning(invites.c.org_id, invites.c.role)
                    row = conn.execute(query).first()
                    if row is None:
                        raise HTTPException(400, "Invalid or expired invitation")
                    org_id, role = row
                member = Member(id=str(uuid4()), email=email, org_id=org_id, role=role)
                conn.execute(users.insert().values(**member.model_dump(), password_hash=password_hash))
                return member
        except IntegrityError:
            raise HTTPException(409, "Account could not be registered") from None

    @api.post("/auth/login", dependencies=[Depends(cache.throttle("login", 20))])
    def login(data: Credentials, response: Response):
        with engine.connect() as conn:
            row = conn.execute(select(users).where(users.c.email == data.email.casefold())).first()
        try:
            hasher.verify(row.password_hash if row else dummy, data.password.get_secret_value())
        except VerifyMismatchError:
            raise HTTPException(401, "Invalid credentials") from None
        if row is None:
            raise HTTPException(401, "Invalid credentials")
        now = int(time.time())
        token = jwt.encode({"sub": row.id, "iss": "tixalith", "aud": "tickets",
                            "iat": now, "exp": now + TTL}, secret, algorithm="HS256")
        response.headers["Cache-Control"] = "no-store"
        return {"access_token": token, "token_type": "bearer", "expires_in": TTL}

    def current(auth: HTTPAuthorizationCredentials | None = Depends(bearer)) -> Member:
        denied = HTTPException(401, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"})
        if not auth:
            raise denied
        try:
            claims = jwt.decode(auth.credentials, secret, algorithms=["HS256"],
                                issuer="tixalith", audience="tickets",
                                options={"require": ["sub", "iat", "exp"]})
        except jwt.InvalidTokenError:
            raise denied from None
        with engine.connect() as conn:
            query = (select(users.c.id, users.c.email, users.c.org_id, users.c.role,
                            revisions.c.revision)
                     .outerjoin(revisions, users.c.org_id == revisions.c.org_id)
                     .where(users.c.id == claims["sub"]))
            row = conn.execute(query).mappings().first()
        if row is None:
            raise denied
        return Member(**row)

    def require(*roles):
        def check(member: Member = Depends(current)):
            if member.role not in roles:
                raise HTTPException(403, "Insufficient permissions")
            return member
        return check

    @api.get("/auth/me")
    def profile(member: Member = Depends(current)) -> Member:
        return member

    @api.post("/organizations/invites", status_code=201)
    def invite(data: Invitation, response: Response, member: Member = Depends(require("admin"))):
        code = secrets.token_urlsafe(32)
        with engine.begin() as conn:
            conn.execute(invites.insert().values(digest=digest(code), org_id=member.org_id,
                                                 role=data.role, expires=int(time.time()) + 3600))
        response.headers["Cache-Control"] = "no-store"
        return {"invite": code, "expires_in": 3600}

    return current, require
