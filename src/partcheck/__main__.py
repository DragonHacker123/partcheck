"""``python -m partcheck``, the same as the ``partcheck`` command."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
