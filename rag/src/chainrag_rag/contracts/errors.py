"""Erreur métier unique du contrat."""
from typing import Optional

from .enums import ErrorCode


class ContractError(Exception):
    def __init__(self, code: ErrorCode, message: str = "",
                 doc_id: Optional[str] = None, request_id: Optional[str] = None):
        super().__init__(f"[{code.value}] {message}")
        self.code = code
        self.message = message
        self.doc_id = doc_id
        self.request_id = request_id