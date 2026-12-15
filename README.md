# Kit POS Desktop release CI

[Published installers and release notes](https://github.com/kitafrica/kit-pos-desktop-release-ci/releases)

The catalog records customer release notes, file sizes, and SHA-256 digests. A push to main verifies the listed distribution files, assembles a draft, and checks GitHub’s stored digests before publishing the archive. Older versions with archived notes only have an empty asset list.

The private application repository calls the Windows candidate workflow at a pinned commit on a trusted code push. Tests, packaging, and three-day candidate artifacts run in the private caller. Production promotion uses the product’s qualification and signing process.
