from __future__ import annotations

import logging
from pathlib import Path
from urllib.parse import urlparse

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

from settings import get_settings

logger = logging.getLogger(__name__)


class S3StorageBackend:
    """AWS S3 (or S3-compatible) object storage for PDFs."""

    def __init__(self) -> None:
        s = get_settings()
        self.bucket = s.s3_bucket
        self.prefix = (s.s3_prefix or "").strip().strip("/")
        access_key = s.aws_access_key_id or s.s3_access_key_id
        secret_key = s.aws_secret_access_key or s.s3_secret_access_key
        if not s.s3_bucket:
            raise RuntimeError("S3_BUCKET is required when STORAGE_BACKEND=s3")
        if not access_key or not secret_key:
            raise RuntimeError(
                "AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY are required for S3 storage"
            )

        kwargs: dict = {
            "aws_access_key_id": access_key,
            "aws_secret_access_key": secret_key,
            "region_name": s.s3_region or "ap-south-1",
            "config": Config(signature_version="s3v4"),
        }
        # Optional custom endpoint (R2, MinIO). Leave empty for real AWS S3.
        if s.s3_endpoint_url:
            kwargs["endpoint_url"] = s.s3_endpoint_url

        self.client = boto3.client("s3", **kwargs)

    def _full_key(self, key: str) -> str:
        key = key.lstrip("/")
        if self.prefix:
            return f"{self.prefix}/{key}"
        return key

    def _parse_uri(self, uri_or_key: str) -> tuple[str, str]:
        """Return (bucket, key) from s3://bucket/key or bare key."""
        value = uri_or_key.strip()
        if value.startswith("s3://"):
            parsed = urlparse(value)
            bucket = parsed.netloc
            key = parsed.path.lstrip("/")
            return bucket, key
        return self.bucket, self._full_key(value)

    def exists(self, key: str) -> bool:
        bucket, full_key = self._parse_uri(key if key.startswith("s3://") else self._full_key(key))
        try:
            self.client.head_object(Bucket=bucket, Key=full_key)
            return True
        except ClientError:
            return False

    def upload_file(self, key: str, local_path: str | Path) -> str:
        full_key = self._full_key(key)
        if str(local_path).lower().endswith(".pdf"):
            self.client.upload_file(
                str(local_path),
                self.bucket,
                full_key,
                ExtraArgs={"ContentType": "application/pdf"},
            )
        else:
            self.client.upload_file(str(local_path), self.bucket, full_key)
        uri = f"s3://{self.bucket}/{full_key}"
        logger.info("Uploaded to %s", uri)
        return uri

    def download_to_path(self, uri_or_key: str, dest: str | Path) -> Path:
        bucket, key = self._parse_uri(uri_or_key)
        dest_path = Path(dest)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        self.client.download_file(bucket, key, str(dest_path))
        return dest_path

    def is_remote_uri(self, value: str | None) -> bool:
        return bool(value) and str(value).startswith("s3://")

    def delete(self, uri_or_key: str) -> bool:
        """Delete one object. Returns True if deleted or already missing."""
        bucket, key = self._parse_uri(uri_or_key)
        try:
            self.client.delete_object(Bucket=bucket, Key=key)
            logger.info("Deleted s3://%s/%s", bucket, key)
            return True
        except ClientError as exc:
            logger.warning("S3 delete failed %s: %s", uri_or_key, exc)
            return False

    def delete_prefix(self, prefix: str) -> int:
        """Delete all objects under prefix (relative to bucket prefix). Returns count."""
        full = self._full_key(prefix).rstrip("/") + "/"
        deleted = 0
        token = None
        while True:
            kwargs: dict = {"Bucket": self.bucket, "Prefix": full}
            if token:
                kwargs["ContinuationToken"] = token
            resp = self.client.list_objects_v2(**kwargs)
            objs = [{"Key": o["Key"]} for o in resp.get("Contents") or []]
            if objs:
                self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": objs})
                deleted += len(objs)
            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")
        return deleted
