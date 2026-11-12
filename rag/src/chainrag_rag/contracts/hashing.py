"""Fonctions de hash partagées : mêmes entrées, mêmes empreintes partout."""
import hashlib
import json

from pydantic import BaseModel


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_hash(model: BaseModel) -> str:
    """SHA-256 d'une sérialisation JSON canonique (clés triées, sans espaces)."""
    payload = json.dumps(model.model_dump(mode="json"), sort_keys=True,
                         separators=(",", ":"), ensure_ascii=False)
    return sha256_hex(payload.encode("utf-8"))


def merkle_root(chunk_hashes: list[str], pipeline_version: str) -> str:
    """Racine de Merkle des hash de chunks (déjà triés par chunk_index),
    liée à la version du pipeline. Préfixes 0x00 (feuille) / 0x01 (noeud)."""
    level = [hashlib.sha256(b"\x00" + bytes.fromhex(h)).digest() for h in chunk_hashes]
    if not level:
        level = [hashlib.sha256(b"").digest()]
    while len(level) > 1:
        if len(level) % 2:
            level.append(level[-1])
        level = [hashlib.sha256(b"\x01" + level[i] + level[i + 1]).digest()
                 for i in range(0, len(level), 2)]
    return sha256_hex(pipeline_version.encode("utf-8") + b"|" + level[0])