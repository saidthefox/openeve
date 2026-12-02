"""What the packaged program starts with (PyInstaller needs a plain script)."""
import sys

from openeve.__main__ import main

sys.exit(main())
