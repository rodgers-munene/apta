"""Settings saved on the Settings page, in the `settings` table, one set per user.

Each value is the user's saved one, else .env, else the default; search preferences and
companies are the saved document, else (for the admin only) search.json / companies.json,
else empty. Resetting deletes the saved row. Each user's Groq key and IMAP login are saved
encrypted in their own table (app.services.secrets) and laid over the same way, but never
returned.

`refresh` reads the session owner's rows and lays them over get_settings() for the current
context. The API refreshes on every signed-in request, ingest runs before they start, and the
worker before each user's turn, so nothing needs a restart.
"""

import logging
from datetime import datetime
from typing import Any

from pydantic import BaseModel, PrivateAttr, ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.ingest.scoring import SearchFileError, SearchPrefs, load_prefs, search_file
from app.ingest.sources.companies import Companies, CompaniesFileError, companies_file, read_companies_file
from app.db.owner import own, owner_of
from app.models import AppSetting, User
from app.services import secrets
from app.schemas.settings import (
    DOCUMENTS,
    ENV_FIELDS,
    GROUPS,
    PATCH_MODELS,
    SettingSource,
    SettingsPatch,
    SettingsRead,
    SettingsValues,
)
from app.services.pipeline import SessionFactory

log = logging.getLogger(__name__)

class Saved(BaseModel):
    """The usable rows of the settings table."""

    values: dict[str, Any]  # key -> JSON value
    updated_at: dict[str, datetime]
    warnings: list[str]
    files: bool = True  # search.json / companies.json are this user's fallback (the admin's only)
    _secret_fields: dict[str, Any] = PrivateAttr(default_factory=dict)  # never serialized


def _is_list(model: type[BaseModel], field: str) -> bool:
    return getattr(model.model_fields[field].annotation, "__origin__", None) is list


def _from_env(group: str, field: str, value: Any) -> Any:
    """A Settings (.env) value in the API's shape: comma-separated strings become lists."""
    if _is_list(GROUPS[group], field) and isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    return value


def _to_env(group: str, field: str, value: Any) -> Any:
    return ",".join(value) if _is_list(GROUPS[group], field) else value


def _validate(key: str, value: Any) -> Any:
    """A saved value checked against today's rules (a source may have been removed since)."""
    if key in DOCUMENTS:
        return DOCUMENTS[key].model_validate(value).model_dump(mode="json")
    group, _, field = key.partition(".")
    if group not in GROUPS or field not in ENV_FIELDS[group]:
        raise ValueError("not a setting")
    return getattr(PATCH_MODELS[group].model_validate({field: value}), field)


async def load(session: AsyncSession) -> Saved:
    """The session owner's saved settings."""
    owner = owner_of(session)
    if owner is None:
        raise RuntimeError("settings belong to a user: load them from a session with an owner")
    user = await session.get(User, owner)
    rows = (await session.scalars(select(AppSetting).where(~AppSetting.key.startswith("_", autoescape=True)))).all()
    saved = Saved(values={}, updated_at={}, warnings=[], files=bool(user and user.is_admin))
    for row in rows:
        try:
            saved.values[row.key] = _validate(row.key, row.value)
            saved.updated_at[row.key] = row.updated_at
        except (ValidationError, ValueError) as e:
            msg = f"saved {row.key} is ignored: {e}".splitlines()[0]
            log.warning("settings: %s", msg)
            saved.warnings.append(msg)
    saved._secret_fields = secrets.overlay(await secrets.load(session), is_admin=bool(user and user.is_admin))
    return saved


def apply(saved: Saved) -> None:
    fields: dict[str, Any] = {}
    docs: dict[str, Any] = {}
    for key, value in saved.values.items():
        if key in DOCUMENTS:
            docs[key] = value
        else:
            group, _, field = key.partition(".")
            fields[ENV_FIELDS[group][field]] = _to_env(group, field, value)
    get_settings.apply({**fields, **saved._secret_fields}, docs, files=saved.files)


async def refresh(session: AsyncSession) -> Saved:
    saved = await load(session)
    apply(saved)
    return saved


async def refresh_with(session_factory: SessionFactory) -> bool:
    """`refresh` in its own session. On failure (table missing, DB down) keep the last values."""
    try:
        async with session_factory() as session:
            await refresh(session)
        return True
    except Exception as e:
        log.warning("settings: couldn't read the settings table (%s); keeping the last values", e)
        return False


def _file_document(name: str, files: bool = True) -> tuple[Any, SettingSource, str | None]:
    """A document's fallback: the file (if `files`), else the defaults. Returns (JSON, source, warning)."""
    if not files:
        return (SearchPrefs() if name == "search" else Companies()).model_dump(mode="json"), "default", None
    try:
        if name == "search":
            path = search_file()
            return load_prefs(path).model_dump(mode="json"), ("file" if path.exists() else "default"), None
        doc = read_companies_file()
        return (doc or Companies()).model_dump(mode="json"), ("file" if doc else "default"), None
    except (SearchFileError, CompaniesFileError) as e:
        empty = SearchPrefs() if name == "search" else Companies()
        return empty.model_dump(mode="json"), "default", str(e).splitlines()[0]


def resolve(saved: Saved) -> SettingsRead:
    env = get_settings.env()
    values: dict[str, dict[str, Any]] = {}
    fallback: dict[str, Any] = {}
    source: dict[str, SettingSource] = {}
    warnings = list(saved.warnings)
    for group, fields in ENV_FIELDS.items():
        values[group], fallback[group] = {}, {}
        for field, attr in fields.items():
            key = f"{group}.{field}"
            fallback[group][field] = _from_env(group, field, getattr(env, attr))
            if key in saved.values:
                values[group][field], source[key] = saved.values[key], "saved"
            else:
                values[group][field] = fallback[group][field]
                source[key] = "env" if attr in env.model_fields_set else "default"
    for name in DOCUMENTS:
        fallback[name], file_source, warning = _file_document(name, saved.files)
        if name in saved.values:
            values[name], source[name] = saved.values[name], "saved"
        else:
            values[name], source[name] = fallback[name], file_source
            if warning:
                warnings.append(warning)
    return SettingsRead(
        values=SettingsValues.model_validate(values),
        fallback=SettingsValues.model_validate(fallback),
        source=source,
        updated_at=saved.updated_at,
        warnings=warnings,
    )


async def _put(session: AsyncSession, key: str, value: Any) -> None:
    stmt = insert(AppSetting).values(user_id=owner_of(session), key=key, value=value)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=[AppSetting.user_id, AppSetting.key], set_={"value": value, "updated_at": func.now()}
        )
    )


async def _has(session: AsyncSession, key: str) -> bool:
    return (await session.scalar(select(AppSetting.key).where(AppSetting.key == key))) is not None


async def update(session: AsyncSession, patch: SettingsPatch) -> SettingsRead:
    """Save what the patch sets, reset what it nulls, then refresh and return everything."""
    reset: list[str] = []
    for group in GROUPS:
        if group not in patch.model_fields_set:
            continue
        part = getattr(patch, group)
        if part is None:
            reset += [f"{group}.{f}" for f in ENV_FIELDS[group]]
            continue
        for field in part.model_fields_set:
            value = getattr(part, field)
            if value is None:
                reset.append(f"{group}.{field}")
            else:
                await _put(session, f"{group}.{field}", value)
    for name in DOCUMENTS:
        if name not in patch.model_fields_set:
            continue
        doc = getattr(patch, name)
        if doc is None:
            reset.append(name)
        else:
            await _put(session, name, doc.model_dump(mode="json"))
    if reset:
        await session.execute(delete(AppSetting).where(AppSetting.key.in_(reset)))
    await session.commit()
    return resolve(await refresh(session))


async def import_files(session: AsyncSession) -> list[str]:
    """First start: copy search.json and companies.json into the session owner's settings, once each.

    A marker row (`_imported.<name>`) keeps a later reset from importing the file again; the
    files stay as the fallback. An invalid file isn't imported (or marked), so it is retried
    after it's fixed. Returns the documents imported.
    """
    done: list[str] = []
    for name, path_of in (("search", search_file), ("companies", companies_file)):
        marker = f"_imported.{name}"
        if await _has(session, marker):
            continue
        path = path_of()
        if not await _has(session, name):
            if not path.exists():
                continue
            value, _, warning = _file_document(name)
            if warning:
                log.warning("settings: %s not imported: %s", path.name, warning)
                continue
            await _put(session, name, value)
            done.append(name)
            log.info("settings: imported %s", path.name)
        await _put(session, marker, {"file": path.name})
    await session.commit()
    return done


async def startup(session_factory: SessionFactory, admin_email: str) -> None:
    """On first start, import the files into the admin's settings (ADMIN_EMAIL). Never raises."""
    email = admin_email.strip().lower()
    if not email:
        return
    try:
        async with session_factory() as session:
            admin_id = await session.scalar(select(User.id).where(User.email == email))
            if admin_id is None:
                return
            await import_files(own(session, admin_id))
    except Exception as e:
        log.warning("settings: import skipped (%s)", e)
