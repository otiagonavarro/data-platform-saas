from datetime import datetime
from typing import Any

from sqlalchemy import inspect


def to_dict(obj: Any, exclude: set[str] | None = None, **extra) -> dict[str, Any]:
    exclude = exclude or set()
    out: dict[str, Any] = {}
    for col in inspect(obj).mapper.column_attrs:  # pyright: ignore[reportUnknownReturnType, reportAttributeAccessIssue, reportOptionalMemberAccess]
        if col.key in exclude:
            continue
        v = getattr(obj, col.key)
        out[col.key] = f"{v.isoformat()}Z" if isinstance(v, datetime) else v
    out |= extra
    return out


def iso(v: datetime | None) -> str | None:
    return f"{v.isoformat()}Z" if v else None
