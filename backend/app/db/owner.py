"""Whose data a database session may see.

Every row of an owned table (a model with the `Owned` mixin) has a `user_id`. A session gets
an owner with `own(session, user_id)`: the API does it when it checks the sign-in, the worker
and the scripts once per user. From then on:

- every ORM SELECT, UPDATE and DELETE that touches an owned model gets `user_id = <owner>`
  added, including `session.get`, relationship loads and counts;
- new objects and ORM INSERT statements get the owner's `user_id` filled in.

So "user B guesses user A's job id" finds nothing (404), with no per-query filter to forget.
A session with no owner raises OwnerMissing on its first owned query instead of seeing every
user's rows. `system(session)` marks the rare session that may (startup recovery, the worker
listing users); it adds no filter and fills in nothing, so inserts there name the user.
"""

import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from sqlalchemy import ForeignKey, event, func, select
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, Session, mapped_column, with_loader_criteria
from sqlalchemy.sql.util import find_tables

_OWNER = "apta_owner"
_SYSTEM = "apta_system"

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class OwnerMissing(RuntimeError):
    """An owned table was queried from a session that has no owner."""


class Owned:
    """Mixin for a table whose rows belong to one user (deleted with the user)."""

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )


def own(session: AsyncSession | Session, user_id: uuid.UUID) -> AsyncSession | Session:
    """Scope the session to one user. Switching owner forgets the objects already loaded."""
    info = session.info
    if info.get(_OWNER) not in (None, user_id):
        session.expunge_all()
    info[_OWNER] = user_id
    info.pop(_SYSTEM, None)
    return session


def system(session: AsyncSession | Session) -> AsyncSession | Session:
    """Let the session see every user's rows (no filter). For startup and the worker only."""
    session.info.pop(_OWNER, None)
    session.info[_SYSTEM] = True
    return session


def owner_of(session: AsyncSession | Session) -> uuid.UUID | None:
    return session.info.get(_OWNER)


def owned_factory(factory: SessionFactory, user_id: uuid.UUID) -> SessionFactory:
    """A session factory whose sessions belong to `user_id` (background tasks, the worker)."""

    @asynccontextmanager
    async def make() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield own(session, user_id)

    return make


def system_factory(factory: SessionFactory) -> SessionFactory:
    @asynccontextmanager
    async def make() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield system(session)

    return make


async def user_lock(session: AsyncSession, key: int) -> None:
    """A transaction-scoped advisory lock for `key` and the session owner only, so one user's
    work never waits on another's."""
    uid = owner_of(session)
    if uid is None:
        raise OwnerMissing("a per-user lock needs a session with an owner")
    await session.execute(select(func.pg_advisory_xact_lock(key, func.hashtext(str(uid)))))


def _required_owner(session: Session, what: str) -> uuid.UUID | None:
    """The owner, None for a system session; raises when there is neither."""
    uid = session.info.get(_OWNER)
    if uid is None and not session.info.get(_SYSTEM):
        raise OwnerMissing(f"{what} needs a session with an owner (app.db.owner.own) or system()")
    return uid


def _owned_tables() -> set:
    """The tables of every model with the Owned mixin (subclasses register themselves on import)."""
    tables, todo = set(), list(Owned.__subclasses__())
    while todo:
        cls = todo.pop()
        todo += cls.__subclasses__()
        if (table := getattr(cls, "__table__", None)) is not None:
            tables.add(table)
    return tables


def _touches_owned(state) -> bool:
    """Whether the statement reads or writes an owned table anywhere: its entities, FROM
    clauses, joins and subqueries (`select(func.count()).select_from(Job)` has no entity)."""
    if any(issubclass(m.class_, Owned) for m in state.all_mappers):
        return True
    owned = _owned_tables()
    return any(t in owned for t in find_tables(state.statement, include_crud=True, include_joins=True))


@event.listens_for(Session, "do_orm_execute")
def _scope_statement(state) -> None:
    if state.is_column_load or not _touches_owned(state):
        return  # deferred columns of an object that was already checked; or nothing owned
    uid = _required_owner(state.session, "querying an owned table")
    if uid is None:
        return
    if state.is_insert:
        state.statement = state.statement.values(user_id=uid)
    elif state.is_select or state.is_update or state.is_delete:
        state.statement = state.statement.options(
            with_loader_criteria(Owned, lambda cls: cls.user_id == uid, include_aliases=True)
        )


@event.listens_for(Session, "before_flush")
def _fill_owner(session: Session, _ctx, _instances) -> None:
    for obj in session.new:
        if isinstance(obj, Owned) and obj.user_id is None:
            uid = _required_owner(session, f"adding a {type(obj).__name__}")
            if uid is None:
                raise OwnerMissing(f"a system session must set user_id on a new {type(obj).__name__}")
            obj.user_id = uid
