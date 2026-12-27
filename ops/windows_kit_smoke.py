"""Synthetic same-desktop capture only. Never register tasks."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from aws_recorder import record

with TemporaryDirectory() as folder:
    record(Path(folder), 35, attempt=uuid4(), variant="Original", agent=True)
print("PASS packaged MP4")
