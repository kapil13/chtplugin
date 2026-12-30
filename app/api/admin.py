"""Admin endpoints. Add new ones to `private`, which always requires a login."""
import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app import auth
from app.db import connect

log = logging.getLogger("saarthiai")
COOKIE = "saarthi_admin"
PATH = "/api/v1/admin"
# Per address: stops fast guessing. Per username: NIST SP 800-63B-4 allows at most
# 100 failures, and this also covers guessing from many addresses.
IP_LIMIT, IP_WINDOW = 5, 15 * 60
USER_LIMIT, USER_WINDOW = 100, 60 * 60


def same_origin(request: Request) -> None:
    """CSRF defence on top of the SameSite cookie: changes must come from our own pages."""
    if request.method not in ("GET", "HEAD"):
        if request.headers.get("origin") != request.app.state.settings.public_url:
            raise HTTPException(403, "This request did not come from the admin page.")


def require_admin(request: Request) -> tuple[int, str]:
    settings = request.app.state.settings
    token = request.cookies.get(COOKIE)
    admin = None
    if token:
        with connect(settings.database_url) as conn:
            admin = auth.session_admin(conn, token, settings.admin_idle_minutes)
    if not admin:
        raise HTTPException(401, "Please log in.")
    return admin


class Login(BaseModel):
    username: str = Field(min_length=1, max_length=auth.MAX_USERNAME)
    password: str = Field(min_length=1, max_length=auth.MAX_PASSWORD)


public = APIRouter(prefix=PATH, dependencies=[Depends(same_origin)])
private = APIRouter(prefix=PATH, dependencies=[Depends(same_origin), Depends(require_admin)])


@public.post("/login")
def login(body: Login, request: Request, response: Response):
    settings, limiter = request.app.state.settings, request.app.state.limiter
    address = request.client.host if request.client else "unknown"
    ip_key, user_key = ("ip", address), ("user", auth.normalise(body.username))
    wait = limiter.take(ip_key, IP_LIMIT, IP_WINDOW) or limiter.take(user_key, USER_LIMIT, USER_WINDOW)
    if wait:
        raise HTTPException(429, "Too many attempts. Try again later.", {"Retry-After": str(wait)})
    with connect(settings.database_url) as conn:
        token = auth.login(conn, body.username, body.password, settings.admin_max_hours)
    if not token:
        log.warning("failed admin login from %s", address)  # never log what was typed
        raise HTTPException(401, "Wrong username or password.")
    limiter.clear(ip_key)
    limiter.clear(user_key)
    log.info("admin login from %s", address)
    # No max-age: the browser drops it on close, and the server enforces both timeouts.
    response.set_cookie(COOKIE, token, path=PATH, httponly=True, samesite="strict",
                        secure=settings.public_url.startswith("https://"))
    return {"username": auth.normalise(body.username)}


@public.post("/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if token:
        with connect(request.app.state.settings.database_url) as conn:
            auth.logout(conn, token)
    response.delete_cookie(COOKIE, path=PATH)
    return {}


@private.get("/me")
def me(admin: tuple[int, str] = Depends(require_admin)):
    return {"username": admin[1]}
