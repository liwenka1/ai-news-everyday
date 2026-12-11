"""Resolve the published latest CLI once for the entire run."""

from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import tempfile


@contextmanager
def latest_deepcode():
    with tempfile.TemporaryDirectory(prefix="daily-news-cli-") as prefix:
        install_env = os.environ.copy()
        install_env.pop("DEEPSEEK_API_KEY", None)
        subprocess.run(
            ["npm", "install", "--global", "--prefix", prefix, "--prefer-online", "--no-audit", "--no-fund",
             "--allow-scripts=@liwenkai/deepcode", "@liwenkai/deepcode@latest"],
            check=True, stdout=sys.stderr, env=install_env,
        )
        binary = str(Path(prefix) / "bin/deepcode")
        subprocess.run([binary, "--version"], check=True, stdout=sys.stderr)
        yield binary
