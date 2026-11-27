import json
import os
import sys
from pathlib import Path

config = json.loads(
    Path(__file__).with_name(
        "matched-environment.json"
    ).read_text()
)

env = os.environ.copy()

for key in config["remove_keys"]:
    env.pop(key, None)

env.update(config["environment"])

assert "KWIN_WAYLAND_NO_PERMISSION_CHECKS" not in env

os.execvpe(
    sys.argv[1],
    sys.argv[1:],
    env,
)
