"""Unified local-disk and Google Cloud Storage persistence with path-traversal protection."""

import io
import mimetypes
import os
from pathlib import Path
from typing import Any, Optional
from PIL import Image
from app.utils.image_signing import build_signed_image_url, normalize_storage_path
from app.utils.logger import get_logger

logger = get_logger("storage_service")


class StorageService:
    """
    Unified Storage abstraction for local filesystem and Google Cloud Storage.
    Encapsulates environment-specific drivers (Local Disk vs GCS) behind a single,
    consistent `{user_id}/{category}/{filename}` path structure.
    """
    def __init__(
        self,
        bucket: Any = None,
        environment: str = "local",
        storage_dir: str = "./storage",
    ):
        self.bucket = bucket
        self.environment = environment
        self.storage_dir = storage_dir
        self.is_local = (self.environment == "local")
        if self.is_local:
            os.makedirs(self.storage_dir, exist_ok=True)

    def _get_storage_path(self, user_id: str, category: str, filename: str) -> str:
        clean_user = normalize_storage_path(user_id)
        clean_cat = normalize_storage_path(category)
        clean_fn = normalize_storage_path(filename)
        return normalize_storage_path(f"{clean_user}/{clean_cat}/{clean_fn}")

    def get_local_file_path(self, relative_path: str) -> str:
        """Resolves a storage key strictly inside `self.storage_dir`, raising ValueError on traversal."""
        clean_path = normalize_storage_path(relative_path)
        base_dir = Path(self.storage_dir).resolve()
        target = (base_dir / clean_path).resolve()
        if not target.is_relative_to(base_dir):
            raise ValueError("Path traversal outside storage directory is not allowed.")
        return str(target)

    def upload_bytes(
        self,
        user_id: str,
        category: str,
        filename: str,
        data: bytes,
        content_type: Optional[str] = None,
    ) -> str:
        storage_path = self._get_storage_path(user_id, category, filename)

        if not content_type:
            content_type, _ = mimetypes.guess_type(filename)
            content_type = content_type or "image/png"

        if self.is_local:
            # Local Dev: Write directly to ./storage/{user_id}/{category}/{filename}
            local_full_path = self.get_local_file_path(storage_path)
            os.makedirs(os.path.dirname(local_full_path), exist_ok=True)
            with open(local_full_path, "wb") as f:
                f.write(data)
            logger.info(f"Saved {len(data)} bytes to local disk: {local_full_path}")
        else:
            # Hosted GCP: Upload to Cloud Storage bucket blob
            if self.bucket is None:
                raise RuntimeError("Cloud Storage bucket is not configured for hosted environment.")
            blob = self.bucket.blob(storage_path)
            blob.upload_from_string(data, content_type=content_type)
            logger.info(f"Uploaded {len(data)} bytes to gs://{getattr(self.bucket, 'name', 'bucket')}/{storage_path}")

        return storage_path

    def upload_pil_image(
        self,
        user_id: str,
        category: str,
        filename: str,
        image: Image.Image,
        format: str = "PNG",
        **kwargs,
    ) -> str:
        eff_format = format.upper()
        buf = io.BytesIO()
        image.save(buf, format=eff_format, **kwargs)
        raw_bytes = buf.getvalue()

        try:
            from app.utils.image_utils import standardize_image_to_srgb
            final_bytes = standardize_image_to_srgb(raw_bytes, target_format=eff_format)
        except Exception:
            final_bytes = raw_bytes

        return self.upload_bytes(
            user_id=user_id,
            category=category,
            filename=filename,
            data=final_bytes,
            content_type=f"image/{eff_format.lower()}",
        )

    def download_bytes(self, storage_path: str) -> bytes:
        clean_path = normalize_storage_path(storage_path)
        if self.is_local:
            local_full_path = self.get_local_file_path(clean_path)
            if not os.path.exists(local_full_path):
                raise FileNotFoundError(f"File not found in local storage: {local_full_path}")
            with open(local_full_path, "rb") as f:
                return f.read()

        if self.bucket is None:
            raise RuntimeError("Cloud Storage bucket is not configured for hosted environment.")
        blob = self.bucket.blob(clean_path)
        if not blob.exists():
            raise FileNotFoundError(f"Blob gs://{getattr(self.bucket, 'name', 'bucket')}/{clean_path} does not exist.")
        return blob.download_as_bytes()

    def get_signed_download_url(self, storage_path: str, expiration_minutes: int = 60) -> str:
        """
        Returns a signed `/api/images/{storage_path}?exp=...&sig=...` delivery URL.
        """
        return build_signed_image_url(storage_path, ttl_seconds=max(60, int(expiration_minutes) * 60))

    def delete_file(self, storage_path: str) -> bool:
        clean_path = normalize_storage_path(storage_path)
        if self.is_local:
            local_full_path = self.get_local_file_path(clean_path)
            if os.path.exists(local_full_path):
                os.remove(local_full_path)
                return True
            return False

        if self.bucket is None:
            return False
        blob = self.bucket.blob(clean_path)
        if blob.exists():
            blob.delete()
            return True
        return False
