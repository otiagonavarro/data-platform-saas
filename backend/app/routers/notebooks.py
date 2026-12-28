import time

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Cell, Notebook, User, utcnow
from ..security import audit, current_user
from ..services import compute  # pyright: ignore[reportMissingImports]
from ..services.kernel import kernels  # pyright: ignore[reportMissingImports]
from ..utils import to_dict  # pyright: ignore[reportMissingImports]

router = APIRouter(prefix="/api/notebooks", tags=["notebooks"])
SEPARATOR = "# COMMAND ----------"


def _serialize(nb: Notebook, with_cells: bool = True) -> dict:
    data = to_dict(nb, cell_count=len(nb.cells))
    if with_cells:
        data["cells"] = [to_dict(c) for c in nb.cells]
    return data


def _get(db: Session, nb_id: int) -> Notebook:
    if nb := db.get(Notebook, nb_id):
        return nb  # pyright: ignore[reportReturnType]
    else:
        raise HTTPException(404, "Notebook não encontrado.")


def _check_write(user: User, nb: Notebook) -> None:
    if user.role == "analyst" and nb.owner != user.email:
        raise HTTPException(403, "Analistas só editam os próprios notebooks.")


class NotebookIn(BaseModel):
    name: str
    folder: str = "/Shared"
    default_language: str = "python"
    cluster_id: int | None = None


@router.get("")
def list_notebooks(user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    rows = db.scalars(select(Notebook).order_by(Notebook.folder, Notebook.name)).all()
    return [_serialize(nb, with_cells=False) for nb in rows]


@router.post("")
def create_notebook(body: NotebookIn, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    folder = body.folder if body.folder.startswith("/") else f"/{body.folder}"
    nb = Notebook(name=body.name, folder=folder.rstrip("/") or "/", default_language=body.default_language,
                  owner=user.email, cluster_id=body.cluster_id)
    nb.cells = [Cell(position=0, language=body.default_language, source="")]
    db.add(nb)
    db.commit()
    audit(db, user.email, "create_notebook", "notebook", nb.id, name=nb.name)
    return _serialize(nb)


@router.get("/{nb_id}")
def get_notebook(nb_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    return _serialize(_get(db, nb_id))


class NotebookPatch(BaseModel):
    name: str | None = None
    folder: str | None = None
    cluster_id: int | None = None
    detach: bool = False


@router.patch("/{nb_id}")
def update_notebook(nb_id: int, body: NotebookPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008  
    nb = _get(db, nb_id)
    _check_write(user, nb)
    if body.name:
        nb.name = body.name
    if body.folder:
        nb.folder = body.folder
    if body.cluster_id is not None or body.detach:
        nb.cluster_id = None if body.detach else body.cluster_id
        kernels.restart(nb.id)
    db.commit()
    return _serialize(nb)


@router.delete("/{nb_id}")
def delete_notebook(nb_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    nb = _get(db, nb_id)
    if nb.owner != user.email and user.role != "admin":
        raise HTTPException(403, "Somente o dono remove o notebook.")
    kernels.restart(nb.id)
    db.delete(nb)
    db.commit()
    audit(db, user.email, "delete_notebook", "notebook", nb_id)
    return {"ok": True}


class CellIn(BaseModel):
    id: int | None = None
    language: str = "python"
    source: str = ""


@router.put("/{nb_id}/cells")
def save_cells(nb_id: int, cells: list[CellIn], user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    """Salva o notebook inteiro (ordem, linguagem e código), preservando as saídas das células existentes."""
    nb = _get(db, nb_id)
    _check_write(user, nb)
    existing = {c.id: c for c in nb.cells}
    new_cells = []
    for pos, c in enumerate(cells):
        cell = existing.pop(c.id, None) if c.id else None
        if cell is None:
            cell = Cell(notebook_id=nb.id)
        if cell.source != c.source or cell.language != c.language:
            cell.source, cell.language = c.source, c.language
        cell.position = pos
        new_cells.append(cell)
    nb.cells = new_cells
    nb.updated_at = utcnow()
    db.commit()
    return _serialize(nb)


def _execute_cell(db: Session, user: User, nb: Notebook, cell: Cell) -> Cell:
    compute.ensure_running(db, nb.cluster_id, user.email)
    kernel = kernels.get(user.id, nb.cluster_id, nb.id)
    started = time.perf_counter()
    status, outputs, count = kernel.run(cell.language, cell.source)
    cell.status, cell.outputs, cell.exec_count = status, outputs, count
    cell.duration_ms = int((time.perf_counter() - started) * 1000)
    cell.last_run_at = utcnow()
    db.commit()
    return cell


class RunIn(BaseModel):
    source: str | None = None
    language: str | None = None


@router.post("/{nb_id}/cells/{cell_id}/run")
def run_cell(nb_id: int, cell_id: int, body: RunIn, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    nb = _get(db, nb_id)
    cell = db.get(Cell, cell_id)
    if not cell or cell.notebook_id != nb.id:  # pyright: ignore[reportAttributeAccessIssue]
        raise HTTPException(404, "Célula não encontrada.")
    if body.source is not None:
        cell.source = body.source  # pyright: ignore[reportAttributeAccessIssue]
    if body.language:
        cell.language = body.language  # pyright: ignore[reportAttributeAccessIssue]
    return to_dict(_execute_cell(db, user, nb, cell))  # pyright: ignore[reportArgumentType]


@router.post("/{nb_id}/run-all")
def run_all(nb_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    nb = _get(db, nb_id)
    results = []
    for cell in nb.cells:
        if not cell.source.strip():
            continue
        _execute_cell(db, user, nb, cell)
        results.append(cell.id)
        if cell.status == "error":
            break
    db.refresh(nb)
    return _serialize(nb)


@router.post("/{nb_id}/restart")
def restart(nb_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    nb = _get(db, nb_id)
    kernels.restart(nb.id)
    for c in nb.cells:
        c.outputs, c.status, c.exec_count = [], None, None
    db.commit()
    return _serialize(nb)


@router.get("/{nb_id}/export", response_class=PlainTextResponse)
def export(nb_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    """Exporta no formato de fonte do Databricks (.py com separadores COMMAND)."""
    nb = _get(db, nb_id)
    chunks = []
    for c in nb.cells:
        if c.language == "python":
            chunks.append(c.source)
        else:
            magic = {"sql": "%sql", "markdown": "%md"}[c.language]
            chunks.append("\n".join(f"# MAGIC {line}".rstrip() for line in [magic, *c.source.splitlines()]))
    body = "# Databricks notebook source\n" + f"\n\n{SEPARATOR}\n\n".join(chunks) + "\n"
    return PlainTextResponse(body, headers={"Content-Disposition": f'attachment; filename="{nb.name}.py"'})


@router.post("/import")
async def import_notebook(folder: str = "/Shared", file: UploadFile = File(...),  # noqa: B008
                          user: User = Depends(current_user), db: Session = Depends(get_db)):  # noqa: B008
    text = (await file.read()).decode("utf-8", errors="replace")
    text = text.removeprefix("# Databricks notebook source\n")
    cells = []
    for pos, chunk in enumerate(text.split(SEPARATOR)):
        lines = chunk.strip("\n").splitlines()
        lang, src = "python", "\n".join(lines)
        if lines and lines[0].startswith("# MAGIC"):
            stripped = [line.removeprefix("# MAGIC").removeprefix(" ") for line in lines]
            head = stripped[0].strip()
            lang = {"%sql": "sql", "%md": "markdown"}.get(head, "python")
            src = "\n".join(stripped[1:] if lang != "python" else stripped)
        cells.append(Cell(position=pos, language=lang, source=src))
    name = (file.filename or "importado").removesuffix(".py")
    nb = Notebook(name=name, folder=folder, owner=user.email, cells=cells or [Cell(position=0)])
    db.add(nb)
    db.commit()
    audit(db, user.email, "import_notebook", "notebook", nb.id)
    return _serialize(nb)
