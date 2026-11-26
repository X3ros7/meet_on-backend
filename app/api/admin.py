import uuid

from fastapi import APIRouter, Depends, Response, status

from app.deps import AdminUser, SessionDep, require_admin
from app.schemas.user import AdminUserCreate, AdminUserUpdate, UserOut
from app.services import users as users_service

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("/users", response_model=list[UserOut])
async def list_users(session: SessionDep) -> list[UserOut]:
    users = await users_service.list_users(session)
    return [UserOut.model_validate(u) for u in users]


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(body: AdminUserCreate, session: SessionDep) -> UserOut:
    user = await users_service.create_user(
        session, name=body.name, email=body.email, password=body.password, role=body.role
    )
    return UserOut.model_validate(user)


@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(
    user_id: uuid.UUID, body: AdminUserUpdate, actor: AdminUser, session: SessionDep
) -> UserOut:
    user = await users_service.admin_update_user(session, actor, user_id, body)
    return UserOut.model_validate(user)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(user_id: uuid.UUID, actor: AdminUser, session: SessionDep) -> Response:
    await users_service.admin_delete_user(session, actor, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
