from io import BytesIO
from pathlib import Path
import math
import re
import secrets
import warnings
from threading import Lock

from PIL import Image, ImageOps, UnidentifiedImageError
from pypdf import PdfReader
from pypdf.errors import PyPdfError
from pypdfium2 import PdfDocument, PdfiumError

from .db import Problem

ART_LIMIT = 12*1024*1024
Image.MAX_IMAGE_PIXELS = 35_000_000
PDFIUM = Lock()


def artwork_file(settings, raw, name):
    if not raw or len(raw)>ART_LIMIT:
        raise Problem("Choose an artwork file under 12 MB.")
    suffix = Path(name or "").suffix.lower()
    safe_name = re.sub(r"[^\w .-]", "_", Path(name or "artwork").name)[-120:]
    width = height = None
    preview = None
    if suffix == ".pdf":
        try:
            if not raw.startswith(b"%PDF-"):
                raise ValueError
            reader = PdfReader(BytesIO(raw),strict=False)
            if reader.is_encrypted or not 1 <= len(reader.pages) <= 200:
                raise ValueError
            preview = pdf_preview(raw)
        except (PdfiumError, PyPdfError, ValueError, OSError, RecursionError, TypeError, KeyError, IndexError) as exc:
            raise Problem("Upload a readable, unencrypted PDF of up to 200 pages.") from exc
        mime = "application/pdf"
    elif suffix in (".jpg",".jpeg",".png"):
        expected = "PNG" if suffix==".png" else "JPEG"
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error",Image.DecompressionBombWarning)
                with Image.open(BytesIO(raw)) as image:
                    if image.format != expected:
                        raise ValueError
                    image.verify()
                with Image.open(BytesIO(raw)) as image:
                    photo = ImageOps.exif_transpose(image).convert("RGBA")
                    width,height = photo.size
                    photo.thumbnail((1000,1000))
                    flat = Image.new("RGB",photo.size,"white")
                    flat.paste(photo,mask=photo.getchannel("A"))
                    preview = BytesIO()
                    flat.save(preview,"JPEG",quality=71,optimize=True)
        except (UnidentifiedImageError,OSError,ValueError,Image.DecompressionBombError,Image.DecompressionBombWarning) as exc:
            raise Problem("Upload a valid JPEG or PNG under 35 megapixels.") from exc
        mime = "image/png" if expected=="PNG" else "image/jpeg"
    else:
        raise Problem("Supported artwork formats are PDF, JPEG and PNG.")
    key = secrets.token_hex(20)
    path = settings.uploads / key
    try:
        path.write_bytes(raw)
        if preview:
            path.with_suffix(".jpg").write_bytes(preview.getvalue())
    except OSError:
        path.unlink(missing_ok=True)
        path.with_suffix(".jpg").unlink(missing_ok=True)
        raise
    return dict(original_name=safe_name,file_key=key,mime=mime,width=width,height=height,preview=bool(preview))


def pdf_preview(raw):
    # PDFium has process-global state. Serialize access from request threads.
    with PDFIUM:
        with PdfDocument(raw) as pdf:
            page = pdf[0]
            try:
                width, height = page.get_size()
                if not all(math.isfinite(side) and 1 <= side <= 200_000 for side in (width,height)):
                    raise ValueError("Invalid PDF page dimensions.")
                scale = min(1.7,1000/max(width,height))
                bitmap = page.render(scale=scale)
                try:
                    image = bitmap.to_pil().convert("RGB")
                    preview = BytesIO()
                    image.save(preview,"JPEG",quality=71,optimize=True)
                    return preview
                finally:
                    bitmap.close()
            finally:
                page.close()
