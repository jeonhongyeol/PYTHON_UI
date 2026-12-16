"""Install manually downloaded, pinned PyNote assets without network access."""

import argparse
import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import autostart
import install_model as model


def matches(path, size, sha):
    return (
        not path.is_symlink()
        and path.is_file()
        and path.stat().st_size == size
        and model.digest(path) == sha
    )


def import_file(target, source_names, folder, size, sha, url):
    if target.is_symlink():
        raise ValueError(f"Symlink not allowed: {target}")
    if matches(target, size, sha):
        print(f"Verified existing: {target}", flush=True)
        return True
    if target.exists() and not target.is_file():
        raise ValueError(f"Not a file: {target}")
    for name in source_names:
        source = folder / name
        if not matches(source, size, sha):
            if source.exists():
                print(f"Size or SHA-256 mismatch: {source}", flush=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(target.parent).free < size:
            raise OSError(f"Insufficient disk space: {target.parent}")
        print(f"Copying and verifying: {source}", flush=True)
        with TemporaryDirectory(dir=target.parent) as temp:
            staged = Path(temp) / target.name
            shutil.copyfile(source, staged)
            if not matches(staged, size, sha):
                raise OSError(f"Copied file verification failed: {source}")
            # Back up only after the replacement has passed verification.
            previous = model.backup(target) if target.exists() else None
            try:
                staged.replace(target)
            except OSError:
                if previous is not None:
                    previous.rename(target)
                raise
        print(f"Installed: {target}", flush=True)
        return True
    print(f"Required: {target.name}\nDownload: {url}\nSave to: {folder}", flush=True)
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="Install all three models")
    parser.add_argument("--downloads", type=Path, default=Path.home() / "Downloads")
    parser.add_argument("--links", action="store_true", help="Print pinned download URLs only")
    parser.add_argument("--start", action="store_true", help="Start PyNote offline after verification")
    args = parser.parse_args()
    os.chdir(model.ROOT)
    folder = args.downloads.expanduser().resolve()
    rows = [
        row for row in model.defaults()
        if args.full or row["id"] == "phi4-mini"
    ]
    urls = {
        row["id"]: row["url"].replace(
            "/resolve/main/", f"/resolve/{model.REVISIONS[row['id']]}/"
        )
        for row in rows
    }
    if args.links:
        print(f"Windows CPU ZIP: {model.RUNTIME}")
        for row in rows:
            print(f"{row['filename']} ({row['bytes']} bytes): {urls[row['id']]}")
        return 0
    if os.name != "nt":
        raise OSError("This installer is for Windows.")
    model.CACHE.mkdir(exist_ok=True)
    Path("Model").mkdir(exist_ok=True)
    with autostart.exclusive():
        # Reuse a working runtime where possible. The existing prepare()
        # performs the final runtime integrity check and offline extraction.
        runtime_zip = model.CACHE / "llama-b13358.zip"
        binary = next(Path("runtime").rglob("llama-server.exe"), None)
        zip_names = (model.RUNTIME.rsplit("/", 1)[-1], runtime_zip.name)
        if (
            not binary
            or not model.probe(binary)
            or any((folder / name).is_file() for name in zip_names)
        ):
            if not import_file(
                runtime_zip, zip_names, folder,
                model.RUNTIME_BYTES, model.RUNTIME_SHA, model.RUNTIME,
            ):
                return 1
        ready = True
        for row in rows:
            if not import_file(
                Path("Model") / row["filename"], (row["filename"],),
                folder, row["bytes"], row["sha256"], urls[row["id"]],
            ):
                ready = False
        if not ready:
            return 1
        failures = model.prepare(single=not args.full, offline=True)
        if failures:
            print("\n".join(failures), file=sys.stderr)
            print(f"Windows CPU ZIP: {model.RUNTIME}", file=sys.stderr)
            return 1
        (model.CACHE / "mode").write_text(
            "full" if args.full else "single", encoding="ascii"
        )
        print("Offline model installation complete.", flush=True)
    # Release the installation lock before autostart acquires its own.
    if args.start:
        return autostart.main("offline")
    print("Run: python autostart.py offline")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Installation failed: {exc}", file=sys.stderr)
        sys.exit(1)
