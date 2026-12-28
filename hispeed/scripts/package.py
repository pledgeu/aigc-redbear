"""Build the standalone source archive; opt in separately for the private bundle."""
import argparse
import gzip
import hashlib
import os
from pathlib import Path
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
EXCLUDE = {
    "node_modules", "dist", "build", "coverage", "__pycache__", "logs", "secrets",
    "credentials.json", "service-account.json", "venv",
}
SUFFIXES = (
    ".pyc", ".log", ".tsbuildinfo", ".key", ".pem", ".p12", ".pfx", ".jks", ".crt",
    ".sqlite", ".sqlite3", ".db", ".sql.gz", ".tar.gz", ".zip", ".har", ".bak",
)
PUBLIC_DOTFILES = {".gitkeep", ".dockerignore", ".gitignore", ".gitattributes", ".env.example"}
PUBLIC_DEV = {"frontend/.env.development", "admin/.env.development"}
PRIVATE = {".env", "env/backend.env", "env/aiend.env", "env/admin.env", "database/catalog.private.json"}


def include(rel, private):
    """Filter directories before traversal. Never descend into data volumes or tool caches."""
    name = rel.name.lower()
    path = rel.as_posix()
    if path in PRIVATE or path == "env/source" or path.startswith("env/source/"):
        return private
    if rel.parts[0] == "env" and len(rel.parts) > 1:
        return path in {"env/offline.env", "env/aiend.env.example", "env/backend.env.example"}
    if name.startswith("."):
        return name in PUBLIC_DOTFILES or path in PUBLIC_DEV or path == ".github"
    return (name not in EXCLUDE and not name.endswith(SUFFIXES)
            and not name.endswith(".env") and ".env." not in name
            and not name.endswith(".private.json"))


def files(root, private):
    for directory, folders, names in os.walk(root, onerror=_fail):
        for name in sorted(folders + names):
            path = Path(directory) / name
            rel = path.relative_to(root)
            if not include(rel, private):
                if name in folders:
                    folders.remove(name)
                continue
            if path.is_symlink():
                raise RuntimeError(f"Unexpected symlink: {rel}")
            if name in names:
                if not path.is_file():
                    raise RuntimeError(f"Not a regular file: {rel}")
                yield rel


def _fail(error):
    raise error


def _write(path, writer):
    """Create 0600 artifacts; never truncate a symlink target or leave a partial file."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            writer(stream)
            stream.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def build(root, destination, *, private=False):
    root = root.resolve()
    if destination.is_symlink():
        raise ValueError("Refusing a symlinked output directory")
    destination = destination.resolve()
    if destination.is_relative_to(root) and destination != root / "dist":
        raise ValueError("Choose dist/ or a directory outside the source tree")
    members = sorted(files(root, private))
    destination.mkdir(parents=True, exist_ok=True)
    output = destination / ("hispeed.tar.gz" if private else "hispeed-source.tar.gz")

    def write_archive(stream):
        with gzip.GzipFile(fileobj=stream, filename="", mode="wb", mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode="w") as archive:
                for rel in members:
                    with (root / rel).open("rb") as source:
                        info = tarfile.TarInfo(f"hispeed/{rel.as_posix()}")
                        info.mode = 0o600 if not include(rel, False) else 0o644
                        info.size = os.fstat(source.fileno()).st_size
                        archive.addfile(info, source)

    _write(output, write_archive)
    checksum = hashlib.sha256()
    with output.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    digest = checksum.hexdigest()
    _write(output.with_suffix(".gz.sha256"), lambda stream: stream.write(f"{digest}  {output.name}\n".encode()))
    return output, len(members), digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-env", action="store_true")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    path, count, sha256 = build(ROOT, args.output_dir, private=args.with_env)
    print(f"{path.name}: {count} files, {path.stat().st_size} bytes, SHA256 {sha256}")
