"""Queue existing answered query logs without changing their original evidence."""
import os

from backend.history_store import HistoryStore


if __name__ == "__main__":
    store = HistoryStore(os.environ["CHAINRAG_DATABASE_URL"])
    store.initialize()
    print(f"Queued {store.queue_existing_query_anchors()} old query logs.")
