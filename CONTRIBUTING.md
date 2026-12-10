# How to contribute
## Read the documentation
Ensure you have read any appropriate documentation for using or developing S.M.I.B. in the [readme](https://github.com/somakeit/smib)

## Bugs
Open our [issue tracker](https://github.com/somakeit/smib/issues) and create a new issue giving us much detail about the bug as possible, how to recreate it, what outcome you expected vs what outcome you got. You can label this issue with the "bug" label.

## Enhancement ideas
If you have a new idea, create an [issue](https://github.com/somakeit/smib/issues) with details of what you would like to see and why it would be helpful and tag the issue with the "enhancement" label.

## Writing patches
If you would like to contribute some code back to the project you are welcome to make a pull request. Ensure an issue exists for your proposed patch and drop a comment in there to let us know you are working on it. Create a fork of the repository, create a new branch for your patch and use that branch to raise a pull request. See the [github documentation](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/proposing-changes-to-your-work-with-pull-requests/creating-a-pull-request) for more information.

### Code conventions
In general we follow [pep8 guidelines](https://peps.python.org/pep-0008/).

Code should be clear in its intent with minimal comments, ensure you use helpful variable and function names and keep functions and methods simple in their scope. More well named simple functions are better than monolithic complex functions with short and cryptic names.

A code update should almost always trigger an update or creation of new documentation; Ensure associated documentation is updated whenever possible with new code patches.

### Tests
We haven't got tests yet, but if we do it will be pytest, feel free to provide pytests for your patch.

### The Python version
`.python-version` is the single source of truth for the Python version, pinned to
major.minor (e.g. `3.14`). uv reads it both for your local environment and inside the
image, so the bot always runs the Python version you develop against - a mismatch between
the two previously caused runtime failures in `pymongo`.

`requires-python` in `pyproject.toml` tracks the same major.minor as a lower bound.
Nothing needs to check the two agree: uv refuses to build if they disagree, e.g.

```
error: The Python request from `.python-version` resolved to Python 3.13.18, which is
incompatible with the project's Python requirement: `>=3.14, <4.0.0`
```

To change the Python version, edit `.python-version` and the `requires-python` bound
together, then run `uv lock`. Renovate proposes both in one pull request.

### Building the image yourself
Running SMIB does not need a local build - [the readme](README.md) covers the published
images. To run your working copy instead:

```sh
docker compose up -d --build
```

That builds the `Dockerfile` and runs it in place of the published image. To build a
particular release, check it out first, e.g. `git checkout v2.0.0`.

The version comes from the git tags (via hatch-vcs), so a plain `docker build` reads it
from the repository's history. CI instead passes the version it worked out from the release
tag:

```sh
docker build --build-arg VERSION=2.4.0 -t smib:local .
```

Note that `.dockerignore` must only list paths that git does not track. Excluding a tracked
path makes git inside the build see it as deleted, which marks the tree dirty and turns a
clean `2.3.0` into something like `2.3.0.post1.dev0+g1234567.d20261210`.

To check an image the way CI does - started against a real MongoDB, waited for until it
reports healthy, and checked that it initialised its database:

```sh
python3 scripts/smoke_test.py --image smib:local
```

### Images and releases
Images are published to the GitHub Container Registry by
[`.github/workflows/publish.yml`](.github/workflows/publish.yml):

- a merge to `master` updates `edge` (the bleeding edge) and `sha-<commit>`
- publishing a GitHub release for a `vX.Y.Z` tag pushes `X.Y.Z`, `X.Y` and moves `latest`.
  A pre-release (e.g. `v2.4.0-beta1`) publishes its own version tag but does not move
  `latest`.

Nothing is pushed until the image has been built and passed the smoke test above. You can
do a full dry run from the Actions tab: run Publish by hand and leave "Push the image to
GHCR" unticked, which builds both architectures and pushes nothing.

#### Previewing a pull request's image
Add the `preview-image` label to a pull request and its image is pushed as
`ghcr.io/somakeit/smib:pr-<number>`, so it can be deployed and tried out. Every later push
to the branch replaces it, and the tag is deleted when the pull request closes. This only
works for branches in this repository; a fork's token cannot write packages.

### Pull request approval
Pull requests will be reviewed by repo admins (code club) at SoMakeIt and providing at least one repo admin approves a review, the code will be merged into the master branch for use on bleeding edge devices. Periodically a release will be created of recent master branch PRs that have been running in production OK.
