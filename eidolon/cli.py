"""Compatibility for the old checkout's editable console script."""

from subaru.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
