import re
import textwrap
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.api.deps import get_current_user
from app.core.llm_safety import strip_dangerous_html
from app.models.note import NoteBase, NoteCreateRequest, NoteUpdateRequest
from app.models.user import UserInDB
from app.repositories.note import note_repo
from app.schemas.response import SuccessResponse
from app.services.activity_service import record_activity_event

router = APIRouter()


def _pdf_escape(text: str) -> str:
    # Keep printable Latin-1 / ASCII characters for standard Helvetica PDF Type1 encoding
    safe = text.encode("latin-1", "replace").decode("latin-1")
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_simple_pdf(title: str, markdown_body: str) -> bytes:
    """Minimal multi-page pure-Python PDF 1.4 generator for study notes export."""
    clean_body = re.sub(r"[`*_>#]+", "", markdown_body or "")
    lines: List[str] = [title or "Study Notes", "=" * min(60, max(12, len(title or "Study Notes"))), ""]
    for raw_line in clean_body.splitlines():
        if not raw_line.strip():
            lines.append("")
            continue
        lines.extend(textwrap.wrap(raw_line, width=82) or [""])

    lines_per_page = 46
    pages_lines = [lines[i : i + lines_per_page] for i in range(0, max(1, len(lines)), lines_per_page)]

    objects: List[bytes] = []
    # 1 = Catalog, 2 = Pages, 3 = Font
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    page_refs: List[str] = []
    page_obj_start = 4
    num_pages = len(pages_lines)
    for p_idx in range(num_pages):
        page_obj_num = page_obj_start + p_idx * 2
        page_refs.append(f"{page_obj_num} 0 R")
    objects.append(f"<< /Type /Pages /Kids [{' '.join(page_refs)}] /Count {num_pages} >>".encode("ascii"))
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    for p_idx, chunk in enumerate(pages_lines):
        page_obj_num = page_obj_start + p_idx * 2
        content_obj_num = page_obj_num + 1
        stream_cmds = ["BT", "/F1 11 Tf", "50 760 Td", "15 TL"]
        for li, line in enumerate(chunk):
            escaped = _pdf_escape(line)
            if li == 0:
                stream_cmds.append(f"({escaped}) Tj")
            else:
                stream_cmds.append(f"T* ({escaped}) Tj")
        stream_cmds.append("ET")
        stream_bytes = "\n".join(stream_cmds).encode("latin-1", "replace")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {content_obj_num} 0 R >>".encode("ascii")
        )
        objects.append(
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii") + stream_bytes + b"\nendstream"
        )

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for idx, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(obj)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF".encode("ascii"))
    return bytes(out)


@router.get("/", response_model=SuccessResponse)
async def list_notes(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    q: Optional[str] = Query(None),
    subject: Optional[str] = Query(None),
    document_id: Optional[str] = Query(None),
    current_user: UserInDB = Depends(get_current_user),
):
    filters = {}
    if subject and subject.strip():
        filters["subject"] = subject.strip()
    if document_id and document_id.strip():
        filters["document_id"] = document_id.strip()

    all_notes = await note_repo.get_by_user(
        current_user.id,
        skip=0,
        limit=500,
        filters=filters,
        sort=[("updated_at", -1)],
    )
    if q and q.strip():
        kw = q.strip().lower()
        all_notes = [
            n
            for n in all_notes
            if kw in (n.title or "").lower()
            or kw in (n.content or "").lower()
            or kw in (n.topic or "").lower()
            or kw in (n.subject or "").lower()
        ]
    total = len(all_notes)
    paged = all_notes[skip : skip + limit]
    return SuccessResponse(
        message="Notes retrieved successfully",
        data={
            "items": [n.model_dump() for n in paged],
            "total": total,
            "skip": skip,
            "limit": limit,
        },
    )


@router.post("/", response_model=SuccessResponse, status_code=status.HTTP_201_CREATED)
async def create_note(
    payload: NoteCreateRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    if payload.idempotency_key:
        coll = note_repo._get_collection()
        existing = await coll.find_one({"user_id": current_user.id, "idempotency_key": payload.idempotency_key})
        if existing:
            from app.models.note import NoteInDB
            return SuccessResponse(message="Note already saved", data=NoteInDB(**existing).model_dump())

    note_base = NoteBase(
        user_id=current_user.id,
        title=strip_dangerous_html(payload.title).strip()[:200],
        content=strip_dangerous_html(payload.content).strip(),
        document_id=payload.document_id,
        topic=strip_dangerous_html(payload.topic).strip()[:300] if payload.topic else None,
        subject=(payload.subject or "General").strip()[:120],
        chapter=payload.chapter.strip()[:120] if payload.chapter else None,
        academic_level=(payload.academic_level or "College").strip()[:60],
        language=(payload.language or "English").strip()[:40],
        note_type=(payload.note_type or "Detailed Notes").strip()[:60],
        idempotency_key=payload.idempotency_key,
    )
    created = await note_repo.create(note_base, user_id=current_user.id)
    try:
        await record_activity_event(
            current_user.id,
            "note_created",
            resource_id=created.id,
            subject=created.subject,
            metadata={"title": created.title},
        )
    except Exception:
        pass
    return SuccessResponse(message="Note saved successfully", data=created.model_dump())


@router.get("/{id}", response_model=SuccessResponse)
async def get_note(id: str, current_user: UserInDB = Depends(get_current_user)):
    note = await note_repo.get_by_id(id, user_id=current_user.id)
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")
    return SuccessResponse(message="Note retrieved successfully", data=note.model_dump())


@router.patch("/{id}", response_model=SuccessResponse)
async def update_note(
    id: str,
    payload: NoteUpdateRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    update_data = payload.model_dump(exclude_unset=True)
    if "title" in update_data and update_data["title"] is not None:
        update_data["title"] = strip_dangerous_html(update_data["title"]).strip()[:200]
        if not update_data["title"]:
            raise HTTPException(status_code=422, detail="Title cannot be empty")
    if "content" in update_data and update_data["content"] is not None:
        update_data["content"] = strip_dangerous_html(update_data["content"]).strip()
        if not update_data["content"]:
            raise HTTPException(status_code=422, detail="Content cannot be empty")

    if not any(k != "expected_version" for k in update_data):
        existing = await note_repo.get_by_id(id, user_id=current_user.id)
        if not existing:
            raise HTTPException(status_code=404, detail="Note not found")
        return SuccessResponse(message="Note unchanged", data=existing.model_dump())

    updated = await note_repo.update(id, update_data, user_id=current_user.id)
    if not updated:
        raise HTTPException(status_code=404, detail="Note not found")
    return SuccessResponse(message="Note updated successfully", data=updated.model_dump())


@router.delete("/{id}", response_model=SuccessResponse)
async def delete_note(id: str, current_user: UserInDB = Depends(get_current_user)):
    ok = await note_repo.delete(id, user_id=current_user.id)
    if not ok:
        raise HTTPException(status_code=404, detail="Note not found")
    return SuccessResponse(message="Note deleted successfully")


@router.get("/{id}/export")
async def export_note(
    id: str,
    format: str = Query("pdf", pattern="^(pdf|md)$"),
    current_user: UserInDB = Depends(get_current_user),
):
    note = await note_repo.get_by_id(id, user_id=current_user.id)
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")
    safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", note.title or "Study_Notes").strip("_") or "Study_Notes"
    if format == "md":
        return Response(
            content=(note.content or "").encode("utf-8"),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{safe_name}.md"'},
        )
    pdf_bytes = build_simple_pdf(note.title, note.content)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.pdf"'},
    )
