import html
import re
from typing import Any, Dict, List
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.api.deps import get_current_user
from app.api.routers.notes import build_simple_pdf
from app.core.llm_safety import strip_dangerous_html
from app.models.mindmap import MindMapBase, MindMapCreateRequest, MindMapUpdateRequest
from app.models.user import UserInDB
from app.repositories.mindmap import mindmap_repo
from app.schemas.response import SuccessResponse
from app.services.activity_service import record_activity_event

router = APIRouter()


def _build_mindmap_svg(title: str, nodes: List[Dict[str, Any]], edges: List[Dict[str, Any]]) -> bytes:
    """Render hierarchical ReactFlow nodes & edges as standalone clean SVG."""
    if not nodes:
        svg = '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="200"><rect width="100%" height="100%" fill="#ffffff"/><text x="40" y="60" font-family="sans-serif" font-size="18">Empty Mind Map</text></svg>'
        return svg.encode("utf-8")

    xs = [float((n.get("position") or {}).get("x", 0)) for n in nodes]
    ys = [float((n.get("position") or {}).get("y", 0)) for n in nodes]
    min_x = min(xs) - 80
    min_y = min(ys) - 80
    width = max(900, int(max(xs) - min_x + 300))
    height = max(500, int(max(ys) - min_y + 180))

    pos_by_id: Dict[str, tuple[float, float]] = {}
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#f8fafc"/>',
        f'<text x="24" y="34" font-family="sans-serif" font-size="18" font-weight="bold" fill="#0f172a">{html.escape(title or "Mind Map")}</text>',
    ]
    for n in nodes:
        nid = str(n.get("id"))
        pos = n.get("position") or {}
        pos_by_id[nid] = (float(pos.get("x", 0)) - min_x, float(pos.get("y", 0)) - min_y)

    for e in edges:
        src = pos_by_id.get(str(e.get("source")))
        tgt = pos_by_id.get(str(e.get("target")))
        if src and tgt:
            x1, y1 = src[0] + 90, src[1] + 24
            x2, y2 = tgt[0] + 90, tgt[1] + 24
            parts.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="#94a3b8" stroke-width="2"/>')

    for n in nodes:
        nid = str(n.get("id"))
        x, y = pos_by_id[nid]
        label = html.escape(str((n.get("data") or {}).get("label") or n.get("label") or nid))[:40]
        parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="180" height="48" rx="10" fill="#ffffff" stroke="#3b82f6" stroke-width="2"/>')
        parts.append(f'<text x="{x + 90:.1f}" y="{y + 29:.1f}" text-anchor="middle" font-family="sans-serif" font-size="12" fill="#0f172a">{label}</text>')

    parts.append("</svg>")
    return "\n".join(parts).encode("utf-8")


@router.get("/", response_model=SuccessResponse)
async def list_mindmaps(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    current_user: UserInDB = Depends(get_current_user),
):
    all_maps = await mindmap_repo.get_by_user(current_user.id, skip=0, limit=500, sort=[("updated_at", -1)])
    total = len(all_maps)
    return SuccessResponse(
        message="Mind maps retrieved successfully",
        data={"items": [m.model_dump() for m in all_maps[skip : skip + limit]], "total": total, "skip": skip, "limit": limit},
    )


@router.post("/", response_model=SuccessResponse, status_code=status.HTTP_201_CREATED)
async def create_mindmap(payload: MindMapCreateRequest, current_user: UserInDB = Depends(get_current_user)):
    if payload.idempotency_key:
        coll = mindmap_repo._get_collection()
        existing = await coll.find_one({"user_id": current_user.id, "idempotency_key": payload.idempotency_key})
        if existing:
            from app.models.mindmap import MindMapInDB
            return SuccessResponse(message="Mind map already saved", data=MindMapInDB(**existing).model_dump())

    created = await mindmap_repo.create(
        MindMapBase(
            user_id=current_user.id,
            title=strip_dangerous_html(payload.title).strip()[:200],
            document_id=payload.document_id,
            note_id=payload.note_id,
            nodes=payload.nodes,
            edges=payload.edges,
            idempotency_key=payload.idempotency_key,
        ),
        user_id=current_user.id,
    )
    try:
        await record_activity_event(current_user.id, "mindmap_saved", resource_id=created.id)
    except Exception:
        pass
    return SuccessResponse(message="Mind map saved successfully", data=created.model_dump())


@router.get("/{id}", response_model=SuccessResponse)
async def get_mindmap(id: str, current_user: UserInDB = Depends(get_current_user)):
    mm = await mindmap_repo.get_by_id(id, user_id=current_user.id)
    if not mm:
        raise HTTPException(status_code=404, detail="Mind map not found")
    return SuccessResponse(message="Mind map retrieved successfully", data=mm.model_dump())


@router.patch("/{id}", response_model=SuccessResponse)
async def update_mindmap(id: str, payload: MindMapUpdateRequest, current_user: UserInDB = Depends(get_current_user)):
    update_data = payload.model_dump(exclude_unset=True)
    if "title" in update_data and update_data["title"] is not None:
        update_data["title"] = strip_dangerous_html(update_data["title"]).strip()[:200]
        if not update_data["title"]:
            raise HTTPException(status_code=422, detail="Title cannot be empty")
    if not any(k != "expected_version" for k in update_data):
        existing = await mindmap_repo.get_by_id(id, user_id=current_user.id)
        if not existing:
            raise HTTPException(status_code=404, detail="Mind map not found")
        return SuccessResponse(message="Mind map unchanged", data=existing.model_dump())
    updated = await mindmap_repo.update(id, update_data, user_id=current_user.id)
    if not updated:
        raise HTTPException(status_code=404, detail="Mind map not found")
    return SuccessResponse(message="Mind map updated successfully", data=updated.model_dump())


@router.delete("/{id}", response_model=SuccessResponse)
async def delete_mindmap(id: str, current_user: UserInDB = Depends(get_current_user)):
    ok = await mindmap_repo.delete(id, user_id=current_user.id)
    if not ok:
        raise HTTPException(status_code=404, detail="Mind map not found")
    return SuccessResponse(message="Mind map deleted successfully")


@router.get("/{id}/export")
async def export_mindmap(
    id: str,
    format: str = Query("svg", pattern="^(svg|pdf)$"),
    current_user: UserInDB = Depends(get_current_user),
):
    mm = await mindmap_repo.get_by_id(id, user_id=current_user.id)
    if not mm:
        raise HTTPException(status_code=404, detail="Mind map not found")
    safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", mm.title or "MindMap").strip("_") or "MindMap"
    if format == "svg":
        svg_bytes = _build_mindmap_svg(mm.title, mm.nodes, mm.edges)
        return Response(
            content=svg_bytes,
            media_type="image/svg+xml",
            headers={"Content-Disposition": f'attachment; filename="{safe_name}.svg"'},
        )
    lines = [f"# {mm.title}", "", "Nodes:"]
    label_map = {str(n.get("id")): str((n.get("data") or {}).get("label") or n.get("label") or n.get("id")) for n in mm.nodes}
    for n in mm.nodes:
        nid = str(n.get("id"))
        desc = (n.get("data") or {}).get("description") or ""
        lines.append(f"- {label_map[nid]}" + (f": {desc}" if desc else ""))
    lines.append("")
    lines.append("Connections:")
    for e in mm.edges:
        lines.append(f"- {label_map.get(str(e.get('source')), e.get('source'))} -> {label_map.get(str(e.get('target')), e.get('target'))}")
    pdf_bytes = build_simple_pdf(mm.title, "\n".join(lines))
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.pdf"'},
    )
