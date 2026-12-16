"""Check a pinned revision on a disposable hosted runner."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.parse import urlsplit
from urllib.request import urlopen


def fetch_source(directory):
    url = os.environ.pop("ARCHIVE_URL", "")
    parts = urlsplit(url)
    revision = parts.path.split("/")[-1]
    expected = Path("revision.sha256").read_text(encoding="ascii").splitlines()[0]
    if (parts.scheme != "https" or parts.netloc != "codeload.github.com"
            or parts.path != "/kitafrica/kit-pos-desktop/legacy.tar.gz/" + revision
            or hashlib.sha256(revision.encode()).hexdigest() != expected):
        raise SystemExit("A fresh approved download is required")
    archive = directory / "input.tar.gz"
    with urlopen(url, timeout=120) as stream, archive.open("xb") as destination:
        if stream.geturl() != url:
            raise SystemExit("Unexpected archive redirect")
        shutil.copyfileobj(stream, destination)
    subprocess.run(["tar", "-xzf", archive, "-C", directory, "--strip-components", "1"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    archive.unlink()


def build(directory):
    work = directory
    # Keep command files, tokens and private process output out of the public runner log.
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("GITHUB_", "ACTIONS_", "RUNNER_", "GH_", "INPUT_"))}
    env["CSC_IDENTITY_AUTO_DISCOVERY"] = "false"

    def run(label, *command):
        print(label, flush=True)
        result = subprocess.run(command, cwd=work, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if result.returncode:
            raise SystemExit(label + " failed")

    if os.name != "nt":
        run("Locked dependencies", "npm", "ci")
        run("Updater tests", "npm", "run", "test:update")
        return
    run("Locked dependencies", "npm.cmd", "ci")
    env["KIT_REQUIRE_PWSH"] = "1"
    run("Windows update helper", "node", "--test", "scripts/tests/update-helper-dryrun.test.mjs")
    run("Compile", "npm.cmd", "run", "build")
    run("Fetch QZ Tray", "curl.exe", "--fail", "--location", "--retry", "3", "--output",
        "build/qz-tray-setup.exe", "https://github.com/qzind/tray/releases/download/v2.3.0/qz-tray-2.3.0%2B1-x86_64.exe")
    with (work / "build/qz-tray-setup.exe").open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != "01a8ae33da31c78f386ef8335024723f2dd2cb7d8bc44ce33079bf6bc0360011":
            raise SystemExit("QZ Tray integrity check failed")
    run("Check Remote bundle", "node", "scripts/fetch-kit-remote-setup.mjs")
    run("Package", "npx.cmd", "--no-install", "electron-builder", "--win", "nsis", "--x64", "--publish", "never")
    output = work / "release"
    installers = list(output.glob("*.exe"))
    if len(installers) != 1 or installers[0].stat().st_size < 1024 * 1024:
        raise SystemExit("Installer count or size check failed")
    with installers[0].open("rb") as stream:
        if stream.read(2) != b"MZ":
            raise SystemExit("Invalid Windows installer header")
    print("Installer verified", flush=True)


if __name__ == "__main__":
    try:
        with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"], ignore_cleanup_errors=True) as root:
            print("Fetch approved revision", flush=True)
            fetch_source(Path(root))
            build(Path(root))
    except Exception:
        raise SystemExit("Windows check stopped during the last reported phase") from None
