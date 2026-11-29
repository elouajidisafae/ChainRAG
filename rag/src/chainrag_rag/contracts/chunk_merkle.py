"""Preuves de chunks pour le format proposé chainrag-chunks-v1."""
from dataclasses import dataclass
from hashlib import sha256
import json
from typing import Sequence

FORMAT = "chainrag-chunks-v1"


@dataclass(frozen=True)
class ChunkLeaf:
    doc_id: str
    version_id: str
    chunk_index: int
    text: str

    def digest(self) -> bytes:
        fields = [FORMAT, self.doc_id, self.version_id, self.chunk_index, self.text]
        encoded = json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return sha256(b"\x00" + encoded).digest()


def _parent(left: bytes, right: bytes) -> bytes:
    return sha256(b"\x01" + left + right).digest()


def _root(digest: bytes, count: int) -> str:
    return sha256(b"\x02" + count.to_bytes(8, "big") + digest).hexdigest()


def build_chunk_proofs(chunks: Sequence[ChunkLeaf]) -> tuple[str, list[list[str]]]:
    """Renvoie la racine et les preuves dans l’ordre des indices de chunks."""
    if not chunks:
        raise ValueError("Le manifeste doit contenir au moins un chunk.")
    document = chunks[0].doc_id, chunks[0].version_id
    for index, chunk in enumerate(chunks):
        if (chunk.doc_id, chunk.version_id) != document or chunk.chunk_index != index:
            raise ValueError("Les chunks doivent appartenir à la même version et être ordonnés dès l’indice zéro.")

    levels = [[chunk.digest() for chunk in chunks]]
    while len(levels[-1]) > 1:
        nodes = levels[-1]
        padded = nodes if len(nodes) % 2 == 0 else nodes + [nodes[-1]]
        levels.append([_parent(padded[i], padded[i + 1]) for i in range(0, len(padded), 2)])

    proofs = []
    for index in range(len(chunks)):
        proof = []
        for nodes in levels[:-1]:
            sibling = index ^ 1
            proof.append(nodes[sibling if sibling < len(nodes) else index].hex())
            index //= 2
        proofs.append(proof)
    return _root(levels[-1][0], len(chunks)), proofs


def verify_chunk_proof(chunk: ChunkLeaf, proof: Sequence[str], count: int, expected_root: str) -> bool:
    """Recalcule la feuille à partir du texte et compare à une racine de confiance."""
    return verify_leaf_proof(chunk.digest(), chunk.chunk_index, proof, count, expected_root)


def verify_leaf_proof(digest: bytes, index: int, proof: Sequence[str], count: int, expected_root: str) -> bool:
    """Verify a recorded leaf digest against a trusted root."""
    if len(digest) != 32 or not 0 <= index < count < 2**64 or len(proof) != (count - 1).bit_length():
        return False
    width = count
    for encoded in proof:
        if not isinstance(encoded, str) or len(encoded) != 64:
            return False
        try:
            sibling = bytes.fromhex(encoded)
        except ValueError:
            return False
        if len(sibling) != 32 or ((index ^ 1) >= width and sibling != digest):
            return False
        digest = _parent(sibling, digest) if index % 2 else _parent(digest, sibling)
        index //= 2
        width = (width + 1) // 2
    return _root(digest, count) == expected_root
