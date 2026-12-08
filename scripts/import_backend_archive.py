#!/usr/bin/env python3
"""Import the historical hyperGames backend archive into backend/ safely."""
from __future__ import annotations
import argparse
import shutil
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", nargs="?", default="HiperGames_backend_0.6.1.tgz")
    args = parser.parse_args()
    archive = (ROOT / args.archive).resolve()
    if not archive.is_relative_to(ROOT) or not archive.is_file():
        raise SystemExit(f"Archive not found inside repository: {args.archive}")
    destination = ROOT / "backend"
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        staging = Path(tmp) / "unpacked"
        staging.mkdir()
        with tarfile.open(archive, "r:gz") as tf:
            members = tf.getmembers()
            if not members:
                raise SystemExit("Archive is empty")
            for member in members:
                path = PurePosixPath(member.name)
                if path.is_absolute() or ".." in path.parts:
                    raise SystemExit(f"Unsafe archive path: {member.name}")
                if member.issym() or member.islnk() or member.isdev():
                    raise SystemExit(f"Unsupported archive entry: {member.name}")
                if not (member.isdir() or member.isfile()):
                    raise SystemExit(f"Unsupported archive entry: {member.name}")
            roots = {PurePosixPath(m.name).parts[0] for m in members if PurePosixPath(m.name).parts}
            if roots != {"backend"}:
                raise SystemExit(f"Expected one top-level 'backend/' directory, got: {sorted(roots)}")
            tf.extractall(staging, filter="data")
        staged_backend = staging / "backend"
        if not staged_backend.is_dir():
            raise SystemExit("Archive does not contain backend/")
        if destination.exists():
            shutil.rmtree(destination)
        shutil.copytree(staged_backend, destination)
    count = sum(1 for p in destination.rglob("*") if p.is_file())
    print("BACKEND_IMPORT_OK")
    print(f"Imported files: {count}")
    print(f"Archive retained: {archive.relative_to(ROOT)}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
