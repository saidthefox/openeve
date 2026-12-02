import os
import sys
import tempfile

# Every test runs against an empty settings folder, never the user's own.
os.environ["OPENEVE_HOME"] = tempfile.mkdtemp(prefix="openeve-test-")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# ...and never against the real public record: tests that share point at a stand-in server themselves.
from openeve import config  # noqa: E402

config.save(public_url="")
