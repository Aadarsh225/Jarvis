"""JARVIS entry point."""

import sys

from jarvis import __version__


def main() -> int:
    print(f"JARVIS {__version__} - scaffolding only; the app is built in later phases.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
