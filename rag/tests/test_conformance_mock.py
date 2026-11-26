import pytest

from chainrag_rag.conformance import GovernanceConformanceSuite
from chainrag_rag.conformance.mock_harness import MockHarness


class TestMockConformance(GovernanceConformanceSuite):
    @pytest.fixture
    def harness(self):
        return MockHarness()
    
#pour asmae
#class TestFabricConformance(GovernanceConformanceSuite):
    #@pytest.fixture
    #def harness(self):
       # return FabricGatewayHarness(base_url="http://localhost:8080", ...)