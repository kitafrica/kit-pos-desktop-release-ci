"""Assemble a GitHub Release from the reviewed public distribution catalog."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

BASE = "https://pos.kit.africa/downloads/pos-desktop/"


def check_assets(version, current, assets):
    setup = f"Kit-POS-Setup-{version}.exe"
    names = {setup, setup + ".blockmap", "latest.yml"}
    if version in {"1.0.0", "3.4.0", "3.4.1"}:
        names = set()
    elif version == "0.9.0-beta.1":
        names = {setup, setup + ".blockmap", f"Kit-POS-{version}-amd64.deb",
                 f"Kit-POS-{version}-arm64.dmg", f"Kit-POS-{version}-x86_64.AppImage"}
    check_locations(version, assets, names)
    if version != current:
        return
    live = json.loads(read(BASE + "windows-release.json"))
    if live.get("verified") is not True or live["version"] != current:
        raise ValueError("Production has not selected this version")
    for role, name in (("installer", setup), ("blockmap", setup + ".blockmap")):
        source = live["artifacts"][role]
        if (source["file"] != version + "/" + name or source["sha256"] != assets[name]["sha256"]
                or source["size"] != assets[name]["size"]):
            raise ValueError("Qualified file differs from catalog")
    feed = read("https://pos.kit.africa/pos-desktop/updates/latest.yml").decode()
    if (f"version: {version}" not in feed.splitlines() or assets[setup]["url"] not in feed
            or live["artifacts"]["installer"]["sha512"] not in feed):
        raise ValueError("Production updater differs from qualified installer")


def read(url):
    return subprocess.run(["curl", "--fail", "--silent", "--show-error", "--retry", "3",
                           "--max-time", "45", "--max-filesize", "262144", url],
                          check=True, capture_output=True).stdout


def check_locations(version, assets, names):
    if set(assets) != names:
        raise ValueError("Unexpected distribution file set")
    for name, item in assets.items():
        if (item["url"] != BASE + version + "/" + name or not re.fullmatch("[a-f0-9]{64}", item["sha256"])
                or not isinstance(item["size"], int) or item["size"] <= 0):
            raise ValueError("Invalid public distribution entry")


def gh(*args, check=True):
    return subprocess.run(["gh", *args], text=True, capture_output=True, check=check)


def publish(*, check_only=False):
    catalog = json.loads(Path("catalog.json").read_text(encoding="utf-8"))
    version = os.environ["VERSION"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-beta\.[0-9]+)?", version):
        raise ValueError("Invalid version")
    release = catalog["releases"][version]
    assets = release["assets"]
    tag = "v" + version
    expected = {a["name"]: ("sha256:" + a["sha256"], a["size"]) for a in assets}
    if len(expected) != len(assets):
        raise ValueError("Duplicate asset")
    current = catalog["current"]
    if not re.fullmatch(r"\d+\.\d+\.\d+", current) or current not in catalog["releases"]:
        raise ValueError("Missing stable selection")
    if tuple(map(int, version.split("-")[0].split("."))) > tuple(map(int, current.split("."))):
        raise ValueError("Unqualified future version")
    by_name = {a["name"]: a for a in assets}
    check_assets(version, current, by_name)
    if check_only:
        return
    fields = "databaseId,isDraft,isPrerelease,body"
    existing = gh("release", "view", tag, "--json", fields, check=False)
    if existing.returncode:
        flags = ["--prerelease"] if "-beta." in version else []
        gh("release", "create", tag, "--draft", "--target", os.environ["GITHUB_SHA"],
           "--title", catalog["product"] + " " + version, "--notes", release["notes"], *flags)
        existing = gh("release", "view", tag, "--json", fields)
    info = json.loads(existing.stdout)
    if info["isPrerelease"] != ("-beta." in version):
        raise ValueError("Unexpected release channel")
    api = "repos/" + os.environ["GITHUB_REPOSITORY"] + "/releases/" + str(info["databaseId"])

    def inventory():
        return {a["name"]: (a["digest"], a["size"]) for a in json.loads(gh("api", api + "/assets?per_page=100").stdout)}

    uploaded = inventory()
    if info["body"].replace("\r\n", "\n").strip() != release["notes"].strip():
        raise ValueError("Release notes differ")
    if any(expected.get(k) != v for k, v in uploaded.items()) or (not info["isDraft"] and uploaded != expected):
        raise ValueError("Existing release differs from catalog")
    if not info["isDraft"]:
        if version == current:
            latest = json.loads(gh("api", "repos/" + os.environ["GITHUB_REPOSITORY"] + "/releases/latest").stdout)
            if latest["tag_name"] != tag:
                raise ValueError("GitHub latest differs from production")
        return
    with tempfile.TemporaryDirectory() as directory:
        for asset in assets:
            name = asset["name"]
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
    if version == current:
        check_assets(version, current, by_name)
    latest = "true" if version == current else "false"
    gh("release", "edit", tag, "--draft=false", "--latest=" + latest)


if __name__ == "__main__":
    try:
        publish(check_only=sys.argv[1:] == ["--check"])
    except subprocess.CalledProcessError as error:
        sys.exit(error.stderr or str(error))
