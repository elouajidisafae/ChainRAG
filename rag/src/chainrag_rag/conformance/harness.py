"""Interface minimale à implémenter pour brancher une gouvernance dans la suite."""
from typing import Protocol

from chainrag_rag.contracts import GovernancePort, Role, StoragePort


class Harness(Protocol):
    gov: GovernancePort
    storage: StoragePort

    def create_workspace(self, workspace_id: str, auto_approve_clean: bool = False) -> None:
        """Crée le Workspace avec sa politique. Doit être idempotent."""

    def grant_role(self, user: str, workspace_id: str, role: Role) -> None:
        """Donne un rôle à un utilisateur dans un Workspace. Doit être idempotent."""

    def set_available(self, available: bool) -> None:
        """Simule une panne (False) ou la fin de la panne (True).
        Lever NotImplementedError si impossible : le test sera ignoré (skip)."""

    def tamper_blob(self, cid: str, new_data: bytes) -> None:
        """Modifie le contenu stocké sous ce CID, sans changer le CID.
        Lever NotImplementedError si impossible : le test sera ignoré (skip)."""