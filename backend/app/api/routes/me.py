from __future__ import annotations

from fastapi import APIRouter, Depends
from psycopg_pool import AsyncConnectionPool

from app.api.deps import get_current_user, require_database_pool
from app.core.auth import AuthUser
from app.db.repositories.profiles import upsert_profile
from app.schemas.profile import Profile

router = APIRouter(prefix="/me", tags=["account"])


@router.get("", response_model=Profile, summary="Current user profile")
async def get_me(
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> Profile:
    async with pool.connection() as conn:
        row = await upsert_profile(conn, user.id, user.email)
    return Profile.model_validate(row)
