from fastapi import APIRouter, Request, Depends

from src.cache import write_allowed
from src.config import settings
from src.database import pool
from src.errors import Problem
from src.models import audit, users
from src.principal import current_user
from src.schemas.auth import AccessToken, Credentials
from src.security import issue_token, password_matches


router = APIRouter(prefix="/auth", tags=["Access"])


@router.post("/login", response_model=AccessToken)
def login(data: Credentials, request: Request):
    username = data.username.lower()
    peer = request.client.host if request.client else "local"
    if not write_allowed(f"login:{peer}", 90) or not write_allowed(f"login-user:{username}", 10):
        raise Problem(429, "login_limited", "Try again in the next minute.")
    with pool.connection() as conn:
        user = users.by_username(conn, username)
        if not password_matches(data.password, user["password_hash"] if user else None):
            raise Problem(401, "bad_credentials", "Verify the username and password.")
        audit.record(conn, user["id"], "auth.login", user["id"], {})
    return {"access_token": issue_token(str(user["id"])), "role": user["role"], "expires_in": settings.token_seconds}


@router.get("/me")
def me(user=Depends(current_user)):
    return user
