"""Build standalone PyInstaller sidecar executable (`job-agent-backend.exe`) for Electron."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

EXCLUDED_MODULES: tuple[str, ...] = (
    "tkinter",
    "_tkinter",
    "tcl",
    "tk",
    "unittest",
    "pydoc",
    "doctest",
    "pytest",
    "pip",
    "setuptools",
    "wheel",
    "pkg_resources",
    "watchfiles",
    "playwright.async_api",
    "matplotlib",
    "numpy",
    "pandas",
    "scipy",
    "IPython",
    "jupyter",
    "PIL.ImageTk",
    "PIL.ImageQt",
    "PyQt5",
    "PyQt6",
    "PySide6",
    "wx",
)

UVICORN_HIDDEN_IMPORTS: tuple[str, ...] = (
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
)

CRYPTO_HIDDEN_IMPORTS: tuple[str, ...] = (
    "cryptography.hazmat.primitives.ciphers.aead",
    "cryptography.hazmat.backends.openssl",
)


def build_pyinstaller_command(
    repo_root: Path,
    *,
    dist_dir: Path,
    work_dir: Path,
    python_exe: str | None = None,
) -> list[str]:
    """Build slim PyInstaller --onedir command with dev/unused module exclusions."""
    entry = repo_root / "Job-auto" / "job_agent" / "sidecar_main.py"
    sep = ";" if os.name == "nt" else ":"
    cmd = [
        python_exe or sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--console",
        "--name",
        "job-agent-backend",
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(work_dir),
        "--specpath",
        str(work_dir),
        "--paths",
        str(repo_root / "Job-auto"),
        "--collect-submodules",
        "job_agent",
        "--collect-submodules",
        "fastapi",
        "--collect-submodules",
        "starlette",
        "--collect-submodules",
        "pydantic",
        "--collect-submodules",
        "google.genai",
        "--collect-data",
        "certifi",
        "--collect-data",
        "playwright",
        "--hidden-import",
        "playwright.sync_api",
        "--hidden-import",
        "pypdf",
        "--hidden-import",
        "yaml",
        "--hidden-import",
        "dotenv",
        "--hidden-import",
        "httpx",
        "--hidden-import",
        "PIL",
        "--add-data",
        f"{repo_root / 'prompts'}{sep}prompts",
        "--add-data",
        f"{repo_root / 'config' / 'user_config.example.yaml'}{sep}config",
        "--add-data",
        f"{repo_root / 'config' / 'extensions.example.yaml'}{sep}config",
    ]
    fe_dist = repo_root / "frontend" / "dist"
    if (fe_dist / "index.html").is_file():
        cmd.extend(["--add-data", f"{fe_dist}{sep}frontend/dist"])
    for mod in (*UVICORN_HIDDEN_IMPORTS, *CRYPTO_HIDDEN_IMPORTS):
        cmd.extend(["--hidden-import", mod])
    for mod in EXCLUDED_MODULES:
        cmd.extend(["--exclude-module", mod])
    cmd.append(str(entry))
    return cmd


def prune_pyinstaller_bundle(bundle_dir: Path) -> dict[str, int]:
    """Remove unused Playwright dev UIs, TS types, stubs, and __pycache__ from _internal."""
    internal = bundle_dir / "_internal"
    if not internal.is_dir():
        return {"removed_files": 0, "removed_dirs": 0, "saved_bytes": 0}

    removed_files = 0
    removed_dirs = 0
    saved_bytes = 0

    for rel_dir in (
        Path("playwright/driver/package/lib/vite"),
        Path("playwright/driver/package/types"),
    ):
        target = internal / rel_dir
        if target.is_dir():
            for p in target.rglob("*"):
                if p.is_file():
                    saved_bytes += p.stat().st_size
                    removed_files += 1
            shutil.rmtree(target, ignore_errors=True)
            removed_dirs += 1

    for cache_dir in list(internal.rglob("__pycache__")):
        if cache_dir.is_dir():
            for p in cache_dir.rglob("*"):
                if p.is_file():
                    saved_bytes += p.stat().st_size
                    removed_files += 1
            shutil.rmtree(cache_dir, ignore_errors=True)
            removed_dirs += 1

    for pattern in ("*.pyi", "*.pdb"):
        for f in internal.rglob(pattern):
            if f.is_file():
                saved_bytes += f.stat().st_size
                f.unlink(missing_ok=True)
                removed_files += 1

    return {
        "removed_files": removed_files,
        "removed_dirs": removed_dirs,
        "saved_bytes": saved_bytes,
    }


def main() -> int:
    desktop_dir = Path(__file__).resolve().parent
    repo_root = desktop_dir.parent
    dist_dir = desktop_dir / "backend-bin"
    work_dir = desktop_dir / "build-pyinstaller"

    if dist_dir.exists():
        shutil.rmtree(dist_dir)
    if work_dir.exists():
        shutil.rmtree(work_dir)

    cmd = build_pyinstaller_command(repo_root, dist_dir=dist_dir, work_dir=work_dir)
    print("[build_backend] Running:", " ".join(cmd))
    subprocess.run(cmd, cwd=str(repo_root), check=True)
    exe_name = "job-agent-backend.exe" if os.name == "nt" else "job-agent-backend"
    bundle_dir = dist_dir / "job-agent-backend"
    built_exe = bundle_dir / exe_name
    if not built_exe.is_file():
        raise FileNotFoundError(f"Expected bundled backend not found: {built_exe}")
    pruned = prune_pyinstaller_bundle(bundle_dir)
    saved_mb = pruned["saved_bytes"] / (1024 * 1024)
    print(
        f"[build_backend] Pruned {pruned['removed_files']} files / "
        f"{pruned['removed_dirs']} dirs ({saved_mb:.2f} MB)"
    )
    print("[build_backend] Ready:", built_exe)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
