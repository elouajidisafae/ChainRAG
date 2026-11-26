import chainrag_rag
from chainrag_rag.envcheck import report


def test_version():
    assert chainrag_rag.__version__


def test_report_structure():
    r = report()
    assert {"python", "environnement", "gpu", "binaires", "paquets"} <= r.keys()