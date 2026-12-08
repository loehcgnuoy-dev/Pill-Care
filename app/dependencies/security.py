import re
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.models.users import User, UserRole
from app.repositories.user_repository import UserRepository
from app.services.jwt import JwtService

security = HTTPBearer(auto_error=False)

# 프론트(frontend/js/api.js) 비로그인 모드: 브라우저마다 만든 X-Session-Token으로 임시(데모) 사용자를 이어 쓴다
_SESSION_TOKEN = re.compile(r"^sess_[A-Za-z0-9]{8,64}$")
GUEST_EMAIL_DOMAIN = "guest.pillcare.local"


async def get_guest_user(session_token: str) -> User:
    if not _SESSION_TOKEN.match(session_token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="세션 토큰 형식이 올바르지 않습니다.")
    email = f"{session_token.lower()}@{GUEST_EMAIL_DOMAIN}"
    user, _ = await User.get_or_create(email=email, defaults={"name": "비회원", "is_demo": True})
    if user.is_deleted:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="만료된 세션입니다.")
    return user


async def get_request_user(
    credential: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
    x_session_token: Annotated[str | None, Header(include_in_schema=False)] = None,
) -> User:
    if credential is None:
        if x_session_token:
            return await get_guest_user(x_session_token)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="로그인이 필요합니다.")
    verified = JwtService().verify_jwt(token=credential.credentials, token_type="access")
    user = await UserRepository().get_active_user(verified.payload["user_id"])
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="인증에 실패했습니다.")
    return user


async def get_admin_user(user: Annotated[User, Depends(get_request_user)]) -> User:
    if user.role != UserRole.ADMIN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="관리자 권한이 필요합니다.")
    return user
