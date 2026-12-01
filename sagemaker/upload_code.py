"""Envoie le code d'entrainement (train.py + fl_core.py) dans fl-artifacts.
A relancer chaque fois que train.py ou fl_core.py change.
Usage : python upload_code.py"""
import io
import tarfile
from pathlib import Path

import boto3

BUCKET = __import__("os").environ.get("BUCKET", "fedmesh-fl-artifacts-482915")
HERE = Path(__file__).parent

buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w:gz") as tar:
    tar.add(HERE / "train.py", arcname="train.py")
    tar.add(HERE / "requirements.txt", arcname="requirements.txt")
    tar.add(HERE.parent / "fl_local" / "fl_core.py", arcname="fl_core.py")
buf.seek(0)
boto3.client("s3", region_name="us-east-1").upload_fileobj(buf, BUCKET, "code/sourcedir.tar.gz")
print(f"code envoye : s3://{BUCKET}/code/sourcedir.tar.gz")

