"""Diagnostic d'environnement : identique en local et sur Colab."""
import importlib.metadata as md
import platform
import shutil
import subprocess
import sys


def is_colab() -> bool:
    try:
        import google.colab  # noqa: F401
        return True
    except ImportError:
        return False


def gpu_info() -> str:
    if shutil.which("nvidia-smi"):
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                capture_output=True, text=True, timeout=10,
            )
            if out.returncode == 0 and out.stdout.strip():
                return out.stdout.strip()
        except Exception:
            pass
    return "aucun GPU détecté"


def pkg_version(name: str) -> str:
    try:
        return md.version(name)
    except md.PackageNotFoundError:
        return "non installé"


def report() -> dict:
    return {
        "python": sys.version.split()[0],
        "os": platform.platform(),
        "environnement": "Colab" if is_colab() else "local",
        "gpu": gpu_info(),
        "binaires": {b: bool(shutil.which(b)) for b in ("git", "tesseract", "ollama")},
        "paquets": {
            p: pkg_version(p)
            for p in ("pydantic", "pytest", "sentence-transformers",
                      "qdrant-client", "pymupdf", "pytesseract", "torch")
        },
    }


if __name__ == "__main__":
    import json
    print(json.dumps(report(), indent=2, ensure_ascii=False))