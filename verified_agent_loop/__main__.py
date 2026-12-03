"""`python -m verified_agent_loop ...` and the `verified-agent-loop` console script."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import loop  # noqa: E402


def main() -> int:
    return loop.main()


def backup_main() -> int:
    import backup_ssh
    return backup_ssh.main()


if __name__ == "__main__":
    sys.exit(main())
