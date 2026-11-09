# chainrag-rag

Partie RAG du projet ChainRAG.

## Installation locale

    cd rag
    python -m venv .venv
    .venv\Scripts\Activate.ps1
    pip install -e ".[dev]"
    python -m pytest

## Diagnostic de l'environnement

    python -m chainrag_rag.envcheck
