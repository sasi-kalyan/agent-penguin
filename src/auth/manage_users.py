"""Create users or reset passwords.

    python src/auth/manage_users.py add <username>
    python src/auth/manage_users.py passwd <username>
"""
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from auth.users import UserError, create_user, set_password  # noqa: E402


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[1] not in ("add", "passwd"):
        print(__doc__)
        return 2
    command, username = argv[1], argv[2]
    password = getpass.getpass("Password: ")
    if password != getpass.getpass("Repeat password: "):
        print("Passwords do not match.")
        return 1
    try:
        (create_user if command == "add" else set_password)(username, password)
    except UserError as exc:
        print(exc)
        return 1
    print(f"User '{username}' {'created' if command == 'add' else 'password updated'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
