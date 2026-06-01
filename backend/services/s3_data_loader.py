from pathlib import Path
import boto3
import os

AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
S3_BUCKET_NAME = os.getenv("S3_BUCKET_NAME", "user2-mid-project-bucket")

s3_client = boto3.client("s3", region_name=AWS_REGION)


def ensure_file_exists_locally(filename: str, local_dir: Path, s3_prefix: str = "raw"):
    local_dir.mkdir(parents=True, exist_ok=True)

    local_path = local_dir / filename
    s3_key = f"{s3_prefix}/{filename}"

    if not S3_BUCKET_NAME:
        raise ValueError("S3_BUCKET_NAME is missing")

    s3_head = s3_client.head_object(
        Bucket=S3_BUCKET_NAME,
        Key=s3_key
    )

    s3_last_modified = s3_head["LastModified"].timestamp()

    should_download = False

    if not local_path.exists():
        should_download = True
    else:
        local_last_modified = local_path.stat().st_mtime

        if s3_last_modified > local_last_modified:
            should_download = True

    if should_download:
        print(f"Downloading {s3_key} from S3...")

        s3_client.download_file(
            S3_BUCKET_NAME,
            s3_key,
            str(local_path)
        )
    else:
        print(f"Using local cached file: {local_path}")

    return local_path

    if __name__ == "__main__":
        print(get_promotion_candidates())
