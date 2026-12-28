"""Shared FastAPI dependencies: database session, tenant and acting user.

Authentication is not enabled yet. The acting user is taken from the
``X-Actor-Id`` header when supplied (the UI does this via its user switcher)
and otherwise defaults to the seeded demo analyst. The tenant is resolved the
same way through ``X-Organization-Id``, defaulting to the seeded organization.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_session
from app.models import Organization, User
from app.services.common import DEFAULT_ACTOR_EMAIL


def get_db() -> Iterator[Session]:
    """Yield a request-scoped database session."""
    yield from get_session()


DbSession = Annotated[Session, Depends(get_db)]


def get_actor(
    session: DbSession,
    x_actor_id: Annotated[UUID | None, Header(alias="X-Actor-Id")] = None,
) -> User:
    """Resolve the user on whose behalf the request is executed."""
    if x_actor_id is not None:
        user = session.get(User, x_actor_id)
        if user is None or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Unknown or inactive acting user.",
            )
        return user

    user = session.scalar(
        select(User).where(User.email == DEFAULT_ACTOR_EMAIL, User.is_active.is_(True))
    )
    if user is None:
        user = session.scalar(
            select(User)
            .where(User.is_active.is_(True))
            .order_by(User.created_at, User.email)
            .limit(1)
        )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No active users exist yet. The database has not been seeded.",
        )
    return user


CurrentUser = Annotated[User, Depends(get_actor)]


def get_organization(
    session: DbSession,
    x_organization_id: Annotated[UUID | None, Header(alias="X-Organization-Id")] = None,
) -> Organization:
    """Resolve the tenant for the request."""
    if x_organization_id is not None:
        org = session.get(Organization, x_organization_id)
        if org is None or not org.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Organization not found.",
            )
        return org

    org = session.scalar(
        select(Organization)
        .where(Organization.is_active.is_(True))
        .order_by(Organization.created_at, Organization.name)
        .limit(1)
    )
    if org is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No active organization exists yet. The database has not been seeded.",
        )
    return org


CurrentOrg = Annotated[Organization, Depends(get_organization)]
