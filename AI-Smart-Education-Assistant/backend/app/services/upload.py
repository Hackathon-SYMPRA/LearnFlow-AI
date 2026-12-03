import hashlib
import io
import os
import uuid
import zipfile

import aiofiles
import pdfplumber
from docx import Document as DocxDocument
from fastapi import HTTPException, UploadFile
from PIL import Image

from app.core.config import settings

UPLOAD_DIRECTORY = settings.UPLOAD_DIRECTORY
ALLOWED_EXTENSIONS = {"pdf", "docx", "txt", "md", "png", "jpg", "jpeg", "gif", "webp"}

_MAX_DOCX_UNCOMPRESSED = 50 * 1024 * 1024  # 50 MB zip-bomb defense
_MAX_DOCX_ENTRIES = 5000

if not os.path.exists(UPLOAD_DIRECTORY):
    os.makedirs(UPLOAD_DIRECTORY, exist_ok=True)


def validate_file(file: UploadFile) -> str:
    filename = file.filename or ""
    if not filename or "." not in filename:
        raise HTTPException(status_code=400, detail="Invalid or missing filename")
    ext = filename.rsplit(".", 1)[-1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '.{ext}'. Allowed: {sorted(ALLOWED_EXTENSIONS)}",
        )
    return ext


def validate_magic_and_structure(data: bytes, ext: str) -> None:
    """Verify non-empty size, real magic bytes, zip-bomb defense, and structural integrity (G8)."""
    if not data:
        raise HTTPException(status_code=400, detail="Empty files (0 bytes) are not allowed.")

    if ext == "pdf":
        if not data.lstrip().startswith(b"%PDF-"):
            raise HTTPException(status_code=400, detail="Invalid or spoofed PDF signature.")
        try:
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                if len(pdf.pages) == 0:
                    raise HTTPException(status_code=400, detail="PDF contains zero pages.")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Corrupted or unreadable PDF: {exc}") from exc

    elif ext == "docx":
        if not data.startswith(b"PK\x03\x04"):
            raise HTTPException(status_code=400, detail="Invalid or spoofed DOCX signature.")
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                infos = zf.infolist()
                if len(infos) > _MAX_DOCX_ENTRIES:
                    raise HTTPException(status_code=400, detail="DOCX archive exceeds entry count limit.")
                total_uncompressed = sum(info.file_size for info in infos)
                if total_uncompressed > _MAX_DOCX_UNCOMPRESSED:
                    raise HTTPException(status_code=400, detail="DOCX exceeds safe uncompressed size limit.")
                names = set(zf.namelist())
                if "word/document.xml" not in names:
                    raise HTTPException(status_code=400, detail="Archive is not a valid DOCX document.")
            DocxDocument(io.BytesIO(data))
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Corrupted DOCX document: {exc}") from exc

    elif ext in {"png", "jpg", "jpeg", "gif", "webp"}:
        magic_ok = (
            (ext == "png" and data.startswith(b"\x89PNG\r\n\x1a\n"))
            or (ext in {"jpg", "jpeg"} and data.startswith(b"\xff\xd8\xff"))
            or (ext == "gif" and (data.startswith(b"GIF87a") or data.startswith(b"GIF89a")))
            or (ext == "webp" and len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP")
        )
        if not magic_ok:
            raise HTTPException(status_code=400, detail=f"Invalid or spoofed .{ext} image signature.")
        try:
            with Image.open(io.BytesIO(data)) as img:
                img.verify()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Damaged image file: {exc}") from exc

    elif ext in {"txt", "md"}:
        if b"\x00" in data or data.startswith((b"%PDF-", b"\x89PNG", b"\xff\xd8\xff", b"PK\x03\x04", b"MZ")):
            raise HTTPException(status_code=400, detail="Binary content cannot be uploaded as text/Markdown.")
        decoded = False
        for enc in ("utf-8", "utf-8-sig", "cp1252", "latin-1"):
            try:
                data.decode(enc)
                decoded = True
                break
            except UnicodeDecodeError:
                continue
        if not decoded:
            raise HTTPException(status_code=400, detail="Text file encoding is invalid.")


async def save_upload_file(upload_file: UploadFile, destination: str, ext: str) -> tuple[int, str]:
    max_size = settings.MAX_UPLOAD_SIZE
    buf = bytearray()
    try:
        while chunk := await upload_file.read(1024 * 1024):
            buf.extend(chunk)
            if len(buf) > max_size:
                raise HTTPException(
                    status_code=400,
                    detail=f"File too large. Maximum allowed size is {max_size // (1024 * 1024)}MB",
                )
        raw_bytes = bytes(buf)
        validate_magic_and_structure(raw_bytes, ext)
        sha256 = hashlib.sha256(raw_bytes).hexdigest()

        async with aiofiles.open(destination, "wb") as out_file:
            await out_file.write(raw_bytes)
        return len(raw_bytes), sha256
    except Exception:
        if os.path.exists(destination):
            try:
                os.remove(destination)
            except OSError:
                pass
        raise
    finally:
        await upload_file.seek(0)


class UploadService:
    async def process_upload(self, file: UploadFile) -> dict:
        ext = validate_file(file)

        unique_filename = f"{uuid.uuid4()}.{ext}"
        storage_path = os.path.join(UPLOAD_DIRECTORY, unique_filename)

        size, sha256 = await save_upload_file(file, storage_path, ext)

        return {
            "file_name": unique_filename,
            "original_name": os.path.basename(file.filename or unique_filename),
            "file_type": ext,
            "file_size": size,
            "sha256": sha256,
            "storage_path": storage_path,
        }


upload_service = UploadService()
