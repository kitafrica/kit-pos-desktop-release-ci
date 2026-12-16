# Kit POS Desktop release CI

[Published installers and release notes](https://github.com/kitafrica/kit-pos-desktop-release-ci/releases)

The release catalog lists file sizes, SHA-256 digests and customer release notes. An empty asset list denotes a notes-only entry.

A push to main checks the current catalog against the production feed before the archive job can run. The job verifies the downloaded files and GitHub's stored digests before publishing a draft. Each installation checks for updates through its existing Kit Africa URL.

## Windows checks

A maintainer starts the check from a reviewed, clean HTTPS checkout of this repository on the latest `main`. Use Node.js 22 or newer and GitHub CLI signed in to github.com with access to the product and release environment. Run the following command locally with a reviewed, full source commit SHA.

```sh
node start-check.mjs <approved-commit-sha>
```

The launcher pushes a digest and a request timestamp to this repository. That push starts the standard GitHub-hosted jobs. The main-only `windows-check` environment supplies a five-minute download for the approved revision, scoped to the public commit. Keep the launcher open until it prints the run link and confirms cleanup. For a retry, run the command again from updated `main`.

The public log reports build phases. The disposable runners discard the test packages. Production releases require separate qualification and signing.
