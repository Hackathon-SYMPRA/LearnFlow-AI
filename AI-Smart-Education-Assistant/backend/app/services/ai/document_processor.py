import asyncio
import base64
import io
import os
import re
import pdfplumber
from docx import Document
from PIL import Image

try:
    import pytesseract
    TESSERACT_IMPORTED = True
except ImportError:
    TESSERACT_IMPORTED = False


class DocumentProcessor:
    def extract_text(self, file_path: str, file_type: str) -> str:
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"File not found: {file_path}")

        file_type = file_type.lower()
        if file_type == "pdf":
            raw_text = self._extract_from_pdf(file_path)
        elif file_type == "docx":
            raw_text = self._extract_from_docx(file_path)
        elif file_type in {"txt", "md"}:
            raw_text = self._extract_from_txt(file_path)
        elif file_type in {"jpg", "jpeg", "png", "gif", "webp"}:
            raw_text = self._extract_from_image(file_path)
        else:
            raise ValueError(f"Unsupported file type for extraction: {file_type}")

        return self.clean_text(raw_text)

    async def extract_text_async(self, file_path: str, file_type: str) -> str:
        ft = file_type.lower()
        text = await asyncio.to_thread(self.extract_text, file_path, ft)
        if not text and ft in {"jpg", "jpeg", "png", "gif", "webp"}:
            try:
                from app.services.ai.generator import ai_generator
                with Image.open(file_path) as img:
                    rgb = img.convert("RGB")
                    buf = io.BytesIO()
                    rgb.save(buf, format="JPEG", quality=85)
                    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
                text = await ai_generator.describe_image_for_rag(b64, os.path.basename(file_path))
                text = self.clean_text(text)
            except Exception:
                pass
        return text

    def clean_text(self, text: str) -> str:
        if not text:
            return ""
        text = text.replace("\x00", "")
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n\s*\n", "\n\n", text)
        return text.strip()

    def _extract_from_image(self, file_path: str) -> str:
        if not TESSERACT_IMPORTED:
            return ""
        try:
            with Image.open(file_path) as image:
                rgb = image.convert("RGB")
                return pytesseract.image_to_string(rgb)
        except Exception:
            return ""

    def _extract_from_pdf(self, file_path: str) -> str:
        text = ""
        try:
            with pdfplumber.open(file_path) as pdf:
                for page in pdf.pages:
                    extracted = page.extract_text()
                    if extracted:
                        text += extracted + "\n"
                    elif TESSERACT_IMPORTED:
                        try:
                            page_img = page.to_image(resolution=200).original
                            ocr_text = pytesseract.image_to_string(page_img)
                            if ocr_text:
                                text += ocr_text + "\n"
                        except Exception:
                            pass
        except Exception as e:
            raise RuntimeError(f"Error processing PDF: {str(e)}")
        return text

    def _extract_from_docx(self, file_path: str) -> str:
        parts = []
        try:
            doc = Document(file_path)
            for para in doc.paragraphs:
                if para.text:
                    parts.append(para.text)
            for table in doc.tables:
                for row in table.rows:
                    row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                    if row_text:
                        parts.append(row_text)
        except Exception as e:
            raise RuntimeError(f"Error processing DOCX: {str(e)}")
        return "\n".join(parts)

    def _extract_from_txt(self, file_path: str) -> str:
        for encoding in ("utf-8", "utf-8-sig", "cp1252", "latin-1"):
            try:
                with open(file_path, "r", encoding=encoding) as f:
                    return f.read()
            except UnicodeDecodeError:
                continue
        raise RuntimeError("Error processing text file: unable to decode encoding")


document_processor = DocumentProcessor()
