"""Publish one tested linux/amd64 image and a short-lived offline copy."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess as sp
import tempfile


def docker(*args, **kw):
    return sp.run(["docker", *args], check=True, **kw)


def build():
    source = os.environ["GITHUB_REPOSITORY"].lower()
    revision = os.environ["GITHUB_SHA"]
    image = "ghcr.io/" + source
    ref = image + ":sha-" + revision
    docker("build", "--pull", "--platform=linux/amd64", "--provenance=false",
           "--label", "org.opencontainers.image.source=https://github.com/" + source,
           "--label", "org.opencontainers.image.revision=" + revision, "-t", ref, ".")
    # xvfb-run relies on a startup signal. Match Compose's init: true so
    # its shell is not PID 1 and can receive this signal.
    test = ["run", "--init", "--rm", "--network=none", "--read-only", "--cap-drop=ALL",
            "--security-opt=no-new-privileges", "--tmpfs", "/tmp:rw,nosuid,nodev,mode=1777"]
    docker(*test, "--entrypoint", "python", ref, "-c",
           "from pathlib import Path; import ast; "
           "[ast.parse(p.read_text(encoding='utf-8-sig')) for p in Path('/app').rglob('*.py')]")
    docker(*test, "--entrypoint", "python", ref, "gacha_tasks/fetch/test_record_store.py")
    docker(*test, "--entrypoint", "xvfb-run", ref, "-a", "python", "-c",
           "from playwright.sync_api import sync_playwright; "
           "p=sync_playwright().start(); b=p.chromium.launch(executable_path='/usr/bin/chromium',headless=False); "
           "assert b.new_page().evaluate('1+1') == 2; b.close(); p.stop()", timeout=150)
    docker(*test, "--user=0:0", "--cap-add=CHOWN", "--tmpfs", "/output:rw,mode=0700",
           ref, "init", image + "@sha256:" + "a" * 64)
    identity = docker("image", "inspect", "-f", "{{.Id}}", ref, capture_output=True, text=True).stdout.strip()
    directory = Path("release")
    directory.mkdir(exist_ok=True)
    archive = directory / "image.tar"
    docker("save", "-o", str(archive), ref)
    with archive.open("rb") as handle:
        sha = hashlib.file_digest(handle, "sha256").hexdigest()
    with tempfile.TemporaryDirectory() as config:
        token = os.environ.pop("PUBLISH_TOKEN")
        docker("--config", config, "login", "ghcr.io", "--username",
               os.environ["GITHUB_ACTOR"], "--password-stdin", input=token, text=True)
        docker("--config", config, "push", ref)
    refs = json.loads(docker("image", "inspect", "-f", "{{json .RepoDigests}}", ref,
                             capture_output=True, text=True).stdout)
    pinned = next(x for x in refs if x.startswith(image + "@sha256:"))
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", identity):
        raise ValueError("Docker returned an invalid image ID")
    manifest = dict(source=source, revision=revision, image=ref, digest=pinned,
                    image_id=identity, archive_sha256=sha, platform="linux/amd64")
    (directory / "release.json").write_text(json.dumps(manifest, indent=2) + "\n")
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as out:
        out.write("### Linux amd64\n\n" + pinned + "\n\nCommit " + revision + "\n")


if __name__ == "__main__":
    build()
