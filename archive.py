"""Assemble a GitHub Release from the reviewed public distribution catalog."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlparse


def gh(*args, check=True):
    return subprocess.run(["gh", *args], text=True, capture_output=True, check=check)


def publish():
    catalog = json.loads(Path("catalog.json").read_text())
    version = os.environ["VERSION"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-beta\.[0-9]+)?", version):
        raise ValueError("Invalid version")
    release = catalog["releases"][version]
    assets = release["assets"]
    tag = "v" + version
    expected = {a["name"]: ("sha256:" + a["sha256"], a["size"]) for a in assets}
    if len(expected) != len(assets):
        raise ValueError("Duplicate asset")
    existing = gh("release", "view", tag, "--json", "databaseId,isDraft,body", check=False)
    if existing.returncode:
        flags = ["--prerelease"] if "-beta." in version else []
        gh("release", "create", tag, "--draft", "--target", os.environ["GITHUB_SHA"],
           "--title", catalog["product"] + " " + version, "--notes", release["notes"], *flags)
    info = json.loads(gh("release", "view", tag, "--json", "databaseId,isDraft,body").stdout)
    api = "repos/" + os.environ["GITHUB_REPOSITORY"] + "/releases/" + str(info["databaseId"])

    def inventory():
        return {a["name"]: (a["digest"], a["size"]) for a in json.loads(gh("api", api + "/assets?per_page=100").stdout)}

    uploaded = inventory()
    if info["body"].replace("\r\n", "\n").strip() != release["notes"].strip():
        raise ValueError("Release notes differ")
    if any(expected.get(k) != v for k, v in uploaded.items()) or (not info["isDraft"] and uploaded != expected):
        raise ValueError("Existing release differs from catalog")
    if not info["isDraft"]:
        return
    with tempfile.TemporaryDirectory() as directory:
        for asset in assets:
            name = asset["name"]
            url = urlparse(asset["url"])
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]+", name) or url.scheme != "https" or url.netloc != catalog["host"] or url.path.rsplit("/", 1)[-1] != name:
                raise ValueError("Invalid public asset location")
            if name in uploaded:
                continue
            path = Path(directory, name)
            subprocess.run(["curl", "--fail", "--silent", "--show-error", "--retry", "4",
                            "--max-time", "600", "--output", str(path), asset["url"]], check=True)
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if digest != asset["sha256"] or path.stat().st_size != asset["size"]:
                raise ValueError("Distribution digest or size differs for " + name)
            gh("release", "upload", tag, str(path))
            path.unlink()
    if inventory() != expected:
        raise ValueError("GitHub asset inventory differs from catalog")
    latest = "true" if version == catalog["current"] else "false"
    gh("release", "edit", tag, "--draft=false", "--latest=" + latest)


if __name__ == "__main__":
    try:
        publish()
    except subprocess.CalledProcessError as error:
        sys.exit(error.stderr or str(error))
