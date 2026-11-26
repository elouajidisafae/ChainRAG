"""Create or reset a local account using its existing Fabric business identifier."""
import argparse
import getpass
import os

from backend.history_store import HistoryStore


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("user_id", help="Exact user ID already granted a workspace role in Fabric")
    parser.add_argument("--system-admin", action="store_true", help="Grant system-wide workspace administration")
    args = parser.parse_args()
    if not args.user_id.strip() or len(args.user_id) > 128:
        parser.error("Enter a nonempty Fabric user ID of up to 128 characters.")
    password = getpass.getpass("Password (at least 12 characters): ")
    if not 12 <= len(password) <= 256 or password != getpass.getpass("Confirm password: "):
        parser.error("Passwords must match and contain 12 to 256 characters.")
    store = HistoryStore(os.environ["CHAINRAG_DATABASE_URL"])
    store.initialize()
    store.set_password(args.user_id, password, system_admin=args.system_admin)
    print(f"Account ready: {args.user_id}")


if __name__ == "__main__":
    main()
