"""Run the usual job, or populate a host directory once without touching existing files."""
import os
from pathlib import Path
import re
import sys

PROJECT = 'arknights-toolbox'
KEY = 'ARKNIGHTS_IMAGE'
UID = 21203
COMMAND = ['xvfb-run', '-a', '-s', '-screen 0 1280x800x24 -nolisten tcp', 'python', '/app/job.py']
DATA = ['data', 'data/daily_tasks', 'data/daily_tasks/raw_data', 'data/daily_tasks/archive', 'data/gacha_tasks', 'data/gacha_tasks/raw_data', 'data/gacha_tasks/analyze', 'data/gacha_tasks/analyze/reports']
FILES = ("README.md", "compose.yaml", ".env.example", "preflight",
         PROJECT + ".service", PROJECT + ".timer")


def initialize(output, templates, pin=None):
    if os.geteuid() != 0 or output.is_symlink() or not output.is_dir():
        raise SystemExit("Use --user 0:0 and mount the project directory at /output.")
    if pin and not re.fullmatch(re.escape("ghcr.io/lianyi-lipper/" + PROJECT) + r"@sha256:[0-9a-f]{64}", pin):
        raise SystemExit("Expected this project's complete local RepoDigest.")
    files = {name: (templates / name).read_bytes() for name in FILES}
    env = files[".env.example"]
    if pin:
        env, count = re.subn(rb"(?m)^" + KEY.encode() + rb"=.*$", (KEY + "=" + pin).encode(), env)
        if count != 1:
            raise SystemExit("Invalid image template.")
    files[".env"] = env
    # Only create known leaves. Never traverse a link, merge releases or change a user's files.
    if output.stat().st_uid != 0:
        raise SystemExit("Use a root-owned project directory.")
    if (output / ".env").is_symlink():
        raise SystemExit("Unexpected symlink at .env.")
    if (output / ".env").exists():
        if not (output / ".env").is_file():
            raise SystemExit("Expected a regular .env file.")
        print("Already initialized. No files changed.")
        return
    dirs = [Path("config"), *map(Path, DATA)]
    for relative in [*dirs, *map(Path, files)]:
        path = output / relative
        if path.is_symlink() or (path.exists() and not (path.is_dir() if relative in dirs else path.is_file())):
            raise SystemExit(f"Unexpected object at {relative}.")
    if any((output / name).exists() and (output / name).read_bytes() != files[name] for name in FILES):
        raise SystemExit("Existing deployment files differ. Use the release tool.")
    os.umask(0o077)
    output.chmod(0o700)
    created = []
    for relative in dirs:
        path = output / relative
        if not path.exists():
            path.mkdir(mode=0o700)
            if relative.parts[0] == "data":
                created.append(path)
    for path in reversed(created):
        os.chown(path, UID, UID, follow_symlinks=False)
    for name, body in files.items():
        path = output / name
        if not path.exists():
            with path.open("xb") as handle:
                handle.write(body)
    print("Deployment files created. Review README.md and .env before enabling the timer.")


def main():
    if sys.argv[1:2] != ["init"]:
        os.execvp(COMMAND[0], [*COMMAND, *sys.argv[1:]])
    if len(sys.argv) > 3:
        raise SystemExit("Usage: init [LOCAL_IMAGE_DIGEST]")
    if not any(line.split()[4] == "/output" for line in Path("/proc/self/mountinfo").read_text().splitlines()):
        raise SystemExit("Mount only the host project directory at /output.")
    initialize(Path("/output"), Path("/deploy"), sys.argv[2] if len(sys.argv) == 3 else None)


if __name__ == "__main__":
    main()
