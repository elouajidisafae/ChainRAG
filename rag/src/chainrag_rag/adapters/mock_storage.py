"""Stockage en mémoire. Le CID est déterministe : dérivé du contenu."""
from chainrag_rag.contracts.enums import ErrorCode
from chainrag_rag.contracts.errors import ContractError
from chainrag_rag.contracts.hashing import sha256_hex


class MockStorage:
    def __init__(self):
        self._blobs: dict[str, bytes] = {}
        self.available = True          # False = simule un IPFS injoignable

    def _up(self):
        if not self.available:
            raise ContractError(ErrorCode.GATEWAY_UNAVAILABLE, "Stockage indisponible")

    def put(self, data: bytes) -> str:
        self._up()
        cid = "bafymock" + sha256_hex(data)[:44]
        self._blobs[cid] = bytes(data)
        return cid

    def get(self, cid: str) -> bytes:
        self._up()
        if cid not in self._blobs:
            raise ContractError(ErrorCode.NOT_FOUND, f"CID inconnu : {cid}")
        return self._blobs[cid]

    def exists(self, cid: str) -> bool:
        self._up()
        return cid in self._blobs

    def tamper(self, cid: str, new_data: bytes) -> None:
        """Réservé aux tests : modifie un contenu sans changer son CID."""
        self._blobs[cid] = bytes(new_data)