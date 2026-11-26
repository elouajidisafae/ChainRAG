from chainrag_rag.adapters.mock_governance import MockGovernance
from chainrag_rag.adapters.mock_storage import MockStorage


class MockHarness:
    def __init__(self):
        self.gov = MockGovernance()
        self.storage = MockStorage()

    def create_workspace(self, workspace_id, auto_approve_clean=False):
        self.gov.create_workspace(workspace_id, auto_approve_clean)

    def grant_role(self, user, workspace_id, role):
        self.gov.grant_role(user, workspace_id, role)

    def set_available(self, available):
        self.gov.available = available
        self.storage.available = available

    def tamper_blob(self, cid, new_data):
        self.storage.tamper(cid, new_data)