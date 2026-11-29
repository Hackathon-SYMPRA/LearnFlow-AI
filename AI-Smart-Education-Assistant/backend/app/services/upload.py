import os
import uuid
import aiofiles
from fastapi import UploadFile, HTTPException
from app.core.config import settings

UPLOAD_DIRECTORY = settings.UPLOAD_DIRECTORY
ALLOWED_EXTENSIONS = {"pdf", "docx", "txt", "png", "jpg", "jpeg"}

if not os.path.exists(UPLOAD_DIRECTORY):
    os.makedirs(UPLOAD_DIRECTORY, exist_ok=True)

def validate_file(file: UploadFile) -> str:
    filename = file.filename or ""
    if not filename or "." not in filename:
        raise HTTPException(status_code=400, detail="Invalid or missing filename")
    ext = filename.rsplit(".", 1)[-1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Unsupported file type. Allowed: {sorted(ALLOWED_EXTENSIONS)}")
    return ext

async def save_upload_file(upload_file: UploadFile, destination: str) -> int:
    max_size = settings.MAX_UPLOAD_SIZE
    size = 0
    try:
        async with aiofiles.open(destination, 'wb') as out_file:
            while content := await upload_file.read(1024 * 1024):
                size += len(content)
                if size > max_size:
                    raise HTTPException(
                        status_code=400,
                        detail=f"File too large. Maximum allowed size is {max_size // (1024 * 1024)}MB"
                    )
                await out_file.write(content)
        return size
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
        
        size = await save_upload_file(file, storage_path)
        
        return {
            "file_name": unique_filename,
            "original_name": os.path.basename(file.filename or unique_filename),
            "file_type": ext,
            "file_size": size,
            "storage_path": storage_path
        }

upload_service = UploadService()
