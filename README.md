# Introduction
This repository stores the generated conda environment files for rachis distributions for a given release cycle (hereafter known as "epoch").

## Repository layout
- `<epoch>/<distro>/` contains the environment files for each distribution, split into `staged/`, `passed/` and `released/` subdirectories.
  - `seed-environment-conda-<os>.yml` (`os` = `linux` or `osx`) is the seed environment used to kick off a distro trial.
  - `rachis-<distro>-<platform>-conda.yml` is the resolved environment for each supported platform (2026.4 onward; earlier epochs use `qiime2-<distro>-<os>-conda.yml`). The supported platforms for each distro are determined by which of these files are present under `passed/`.
- [data.yaml](https://github.com/qiime2/distributions/blob/dev/data.yaml) contains the released, active (dev) and next epochs, the list of distros, and every package with its repository and the distros it's included in.
- `latest/passed/` contains the most recent passed environment files for each distro/platform.
- `plugins/` contains the rachis Claude plugin (see [Claude plugin](#claude-plugin) below).

# Github Actions
These are used by maintainers to build and deploy various components of a rachis distribution. For the order in which these are run during each release cycle, refer to the [Release Playbook](https://github.com/rachis-org/roadmap/blob/main/shared/procedures/release_playbook.md).

## Manual Triggers

### Distro trials
| **Name** | **Description** | **Preconditions** |
| :--- | :--- | :--- |
| [**cron-prepare-linux\***](https://github.com/qiime2/distributions/actions/workflows/cron-prepare-linux.yaml) | Set up consecutive `linux-64` distribution trials for the [active epoch](https://github.com/qiime2/distributions/blob/dev/data.yaml#L4). | Initial Linux seed environments exist for each distribution selected in the workflow. |
| [**cron-prepare-osx\***](https://github.com/qiime2/distributions/actions/workflows/cron-prepare-osx.yaml) | Set up consecutive macOS distribution trials (for the available osx architectures for each distro) for the [active epoch](https://github.com/qiime2/distributions/blob/dev/data.yaml#L4). | Initial macOS seed environments exist for each distribution selected in the workflow. |
| [**create-prepare-pr-linux**](https://github.com/qiime2/distributions/actions/workflows/create-prepare-pr-linux.yaml) | Set up a single `linux-64` distribution trial for the [active epoch](https://github.com/qiime2/distributions/blob/dev/data.yaml#L4). | An initial Linux seed environment exists for the selected distribution. |
| [**create-prepare-pr-osx**](https://github.com/qiime2/distributions/actions/workflows/create-prepare-pr-osx.yaml) | Set up macOS distribution trials for the [active epoch](https://github.com/qiime2/distributions/blob/dev/data.yaml#L4). The `platforms` input selects which osx architectures to prepare (default: `osx-64` and `osx-arm64`). | An initial macOS seed environment exists for the selected distribution. |

\* Also runs on a cron schedule (Sundays at 00:00 UTC). Distros run in sequence, so if one distro's trial fails, the distros after it are skipped (not tested). Failed trial jobs are automatically re-run up to 3 times. If a trial still fails, it can be restarted by re-running the failed PR and then re-running the most recent relevant `cron-prepare-*` workflow, which will resume waiting on and issuing PRs.

### Release
| **Name** | **Description** | **Preconditions** |
| :--- | :--- | :--- |
| [**ci-join-release**](https://github.com/qiime2/distributions/actions/workflows/ci-join-release.yaml) | Create release branches and release/dev tags for all packages in data.yaml, then generate the collated changelog. | Repository freeze is in effect and the weekend Prepare trials have passed. |
| [**release-builds**](https://github.com/qiime2/distributions/actions/workflows/release-builds.yaml) | Open a release PR for each distribution (in sequence), wait for the release trials to pass and merge them, then build and push docker images. Distros that have already been released are skipped, so this can be re-run after a manual fix. | `ci-join-release` has completed. |
| [**release-docker**](https://github.com/qiime2/distributions/actions/workflows/release-docker.yaml) | Build and publish a docker container to quay.io using the [Dockerfile.base](https://github.com/qiime2/distributions/blob/dev/Dockerfile.base). Only needed if the automated docker build in `release-builds` fails. | There exists a repository that `qiime2+q2d2` may push to on quay.io and the release environment exists for the selected distribution and epoch. |
| [**release-docs**](https://github.com/qiime2/distributions/actions/workflows/release-docs.yaml) | Rebuild readthedocs sites for the new release. | `release-builds` has completed. |
| [**release-websites**](https://github.com/qiime2/distributions/actions/workflows/release-websites.yaml) | Rebuild qiime2.org and rachis.org to re-render the news feed with the changelog. | The release announcement has been published on the Forum. |
| [**ci-collate-changelog**](https://github.com/qiime2/distributions/actions/workflows/ci-collate-changelog.yaml) | Generate the collated changelog for the release. Runs automatically at the end of `ci-join-release`; can be run on its own to regenerate the changelog without creating new tags. | Release tags exist for the active epoch. |

### Dev bump
| **Name** | **Description** | **Preconditions** |
| :--- | :--- | :--- |
| [**bump-epochs**](https://github.com/qiime2/distributions/actions/workflows/bump-epochs.yaml) | Bump the release/development epochs in data.yaml. | The release is complete. |
| [**bump-builds**](https://github.com/qiime2/distributions/actions/workflows/bump-builds.yaml) | Run Prepare trials for each distribution (in sequence) under the new development epoch. | `bump-epochs` has completed. Must finish before the Sunday cron fires. |
| [**bump-docs**](https://github.com/qiime2/distributions/actions/workflows/bump-docs.yaml) | Dev bump readthedocs projects (in sequence, waiting for each readthedocs build to pass before merging). | `bump-builds` has completed. |
| [**update-dev-epoch-tag**](https://github.com/qiime2/distributions/actions/workflows/update-dev-epoch-tag.yaml) | Replace the dev epoch tag on all packages in data.yaml (i.e. if the next release date changes). | data.yaml contains the updated epochs. |

### Patch releases
| **Name** | **Description** | **Preconditions** |
| :--- | :--- | :--- |
| [**patch-release-builds**](https://github.com/qiime2/distributions/actions/workflows/patch-release-builds.yaml) | Replace the existing release branch for a distribution, open a new release PR with the patched package versions, run the release trial, and build and push docker images. | Patch commits have been cherry-picked onto the relevant plugin `Release-<epoch>` branches. |
| [**ci-collate-patch-changelog**](https://github.com/qiime2/distributions/actions/workflows/ci-collate-patch-changelog.yaml) | Generate a per-plugin list of changes between the release and the current patch builds. | All patch builds have completed. |

### Docker
| **Name** | **Description** | **Preconditions** |
| :--- | :--- | :--- |
| [**dev-docker**](https://github.com/qiime2/distributions/actions/workflows/dev-docker.yaml) | Build and push a dev docker image for a distribution from the active epoch (moshpit runs automatically at the end of `cron-prepare-linux`). | A passed environment exists for the selected distribution. |

## Automated Triggers
| **Name** | **Description** | **Preconditions** |
| :--- | :--- | :--- |
| [**ci-distro-trial-linux**](https://github.com/qiime2/distributions/actions/workflows/ci-distro-trial-linux.yaml) | Run the `linux-64` trial for a given distro and epoch. | A Pull Request changes `seed-environment-conda-linux.yml` for a *single* distribution and epoch. |
| [**ci-distro-trial-osx**](https://github.com/qiime2/distributions/actions/workflows/ci-distro-trial-osx.yaml) | Run the macOS trial(s) for a given distro and epoch. There is specialized routing for different branch names (see below). | A Pull Request changes `seed-environment-conda-osx.yml` for a *single* distribution and epoch. |
| [**weekly-trial-report**](https://github.com/qiime2/distributions/actions/workflows/weekly-trial-report.yaml) | Runs Monday at 05:00 UTC. Reports on the Sunday cron trials: opens an issue with any failures (and recurring flakes) and a PR updating `trial-failure-tracking.yml`. Nothing is opened if every trial passed. Can be run manually with `publish` off for a dry run. | |
| [**update-copyright-headers**](https://github.com/qiime2/distributions/actions/workflows/update-copyright-headers.yaml) | Runs January 4th. Updates the copyright year in QIIME 2 headers. | |

### Specialized branch behavior
For the distro-trial workflows, the behavior will depend on the branch name:

The most general behavior is to identify what has changed in the environment, patch dependent plugins to support any different versions, and run tests. In the event a branch matching the name of the source PR's branch is found in the plugin, that plugin will be rebuilt from that branch before building the distro and testing (not applicable to `Paired-*` runs). Note that for all specialized branch behavior listed below, branches must be created from the canonical repositor(ies) in question, rather than from a fork of the canonical.

#### `Prepare-*`
When the distributions branch matches the pattern `Prepare-<platform-label>-<epoch>/<distro>[anything else]`,
the matching platform trial will run. Valid platform labels are `linux-64`, `osx-64`, and `osx-arm64`. All packages will be rebuilt and tested from the default branch. Built packages will be uploaded as a conda channel to [packages.qiime2.org](https://packages.qiime2.org/qiime2) under the respective `/qiime2/<epoch>/<distro>/passed/` directory.

#### `Language-*`
When the distributions branch matches the pattern `Language-<platform-label>-<paired-description>/<distro>`,
the matching platform trial will run. Each package will be rebuilt and tested from its `Language-<platform-label>-<paired-description>` branch if it exists, then its `Language-<paired-description>` branch, else the default branch. The `<paired-description>` must match exactly between the distributions branch and the plugin branch(es).

Language- trials are only ever meant to be tests, and never upload the built packages. Once a Language- trial is passing (and the paired plugin changes have been merged), a Prepare- PR with the same seed environment changes is what adds them into the ecosystem. To test plugin changes without any dependency changes, the Language- PR can just add a comment line to the relevant seed environment to kick off the trial. For the full process, refer to [Updating External Dependencies within the rachis Ecosystem](https://github.com/rachis-org/roadmap/blob/main/shared/procedures/updating_external_deps.md).

#### `Release-*`
When the distributions branch matches the pattern `Release-<epoch>/<distro>[anything else]`,
all available platform trials for that distro will run. `linux-64` runs from the Linux seed environment change, and macOS routing is determined by the resolved environment files present under `passed/` for that distro (currently `rachis-<distro>-osx-64-conda.yml` and `rachis-<distro>-osx-arm64-conda.yml`). Packages will be rebuilt and tested from the corresponding plugin `Release-<epoch>` branch if it exists, else the default branch. Built packages will be uploaded as a conda channel to [packages.qiime2.org](https://packages.qiime2.org/qiime2) under the respective `/qiime2/<epoch>/<distro>/released/` directory.

#### `Paired-*`
Unlike the distro trial branch patterns above, `Paired-*` is a convention used on plugin repositories (via `lib-ci-dev`, see below). When a repository's branch matches the pattern `Paired-<anything>`, a modified version of the standard `ci-dev` workflow will run that will first install the shared distribution for all repositories that have a matching `Paired-*` branch. Within this environment, an editable install (via `make dev`) for each `Paired-*` branch will be used to run the tests. This allows for all necessary changes to be present within the environment, so multi-plugin dependent changes can be tested simultaneously. As an example, for a `Paired-*` branch shared by `q2-types` and `q2-sample-classifier`, the effective distribution resolved for the run would be `qiime2`. After the test suite passes on an open PR, an automated comment will be added that lists the reverse dependencies for the plugin associated with the open PR. This serves as a reminder for any API changes or compatibility updates associated with the `Paired-*` changes to be manually reviewed. An example of this paired PR behavior and automated comment format can be found in [q2-types](https://github.com/qiime2/q2-types/pull/396) and [q2-sample-classifier](https://github.com/qiime2/q2-sample-classifier/pull/248).

## Reusable workflows
These are called from plugin repositories (e.g. `uses: qiime2/distributions/.github/workflows/lib-ci-dev.yaml@dev`).

| **Name** | **Description** |
| :--- | :--- |
| [**lib-ci-dev**](https://github.com/qiime2/distributions/blob/dev/.github/workflows/lib-ci-dev.yaml) | Standard plugin CI. Builds and tests the plugin on each platform supported by its distro, validates the PR title and template, and handles `Paired-*` branches. |
| [**lib-post-paired-comment**](https://github.com/qiime2/distributions/blob/dev/.github/workflows/lib-post-paired-comment.yaml) | Posts the reverse dependencies comment for `Paired-*` PRs (including PRs from forks). |
| [**lib-community-ci**](https://github.com/qiime2/distributions/blob/dev/.github/workflows/lib-community-ci.yaml) | CI for community plugins, tested against a given environment file. |

Workflows prefixed with `lib-` that aren't listed above are only called from workflows within this repository.

### Composite actions
Shared logic lives in composite actions under `.github/actions/`, which are called from workflows with `uses: qiime2/distributions/.github/actions/<action>@dev`. Conventions:
- Each action has an `action.yml` (not `.yaml`) and a script under `bin/` (with `#!/usr/bin/env python` and the executable bit set), which imports shared code from `.github/actions/src/`.
- Inputs are passed to the script as JSON via `ActionAdapter`, and a returned dict is written to the action's outputs.
- Tokens are passed as env vars on individual steps, never as action inputs (inputs are echoed to the log).

## Creating a new distribution
When creating a new distribution, the following steps should be taken.

In a PR (branch name doesn't matter):
1. Add the distribution name to the top-level `distros` list within [data.yaml](https://github.com/qiime2/distributions/blob/dev/data.yaml).
2. For all existing plugins that should be included, make sure the new distro name is added to their `distros` entry within data.yaml.
3. For any new plugins that should be added, create new (alphabetized) entries in data.yaml with the plugin name, the github repo (`org/repo`), and the distributions it should be included in. Optionally include a `display_name` (used in the changelog) and a `primary_distro` (used for `Paired-*` testing); see the example at the top of data.yaml.

Once these changes are in place, this PR can then be merged into dev (no GHAs will run with changes to data.yaml).

Before a new Prepare PR can be created to test this distribution, the new distro-specific channel will need to be added on our static site server (i.e. packages.qiime2.org). SSH into the server, add the new channel under the current development epoch, and within that channel add directories for `staged`, `passed`, and `released`.

Once this channel has been added, a Prepare PR can be opened (branch name must begin with `Prepare-<platform-label>-`) with the following changes:
1. Under the current development epoch directory, create a new subdirectory for the new distribution. Within this new distro subdirectory, create a `passed` directory.
2. Under `<new-distro>/passed`, create `seed-environment-conda-linux.yml`. If the distro should support macOS, also create `seed-environment-conda-osx.yml`. These files contain all of the plugins and their templated dependencies, along with the channels where they should be installed from (examples [linux](https://github.com/qiime2/distributions/blob/dev/2027.1/tiny/passed/seed-environment-conda-linux.yml) and [osx](https://github.com/qiime2/distributions/blob/dev/2027.1/tiny/passed/seed-environment-conda-osx.yml)).
3. Start filling in each seed environment by including all of the necessary plugins within this distribution (i.e. `qiime2`, `q2-types`, etc). For each plugin that's included, check their `conda-recipe/meta.yaml` file for any dependencies with this templated structure. These are the dependencies that must be added into the recipe in addition to the primary plugins contained in the distro. If you're unsure of what version to assign to these dependencies, just look at the current development epoch environment file for another distribution where they're included (this templating structure will only be used for distro inclusive plugins).
4. Once all plugins and their templated dependencies have been added, make sure to include the correct channels at the top of each seed environment file. The first channel should be any **existing** distribution's current development epoch `passed` channel (examples [linux](https://github.com/qiime2/distributions/blob/dev/2027.1/tiny/passed/seed-environment-conda-linux.yml#L2) and [osx](https://github.com/qiime2/distributions/blob/dev/2027.1/tiny/passed/seed-environment-conda-osx.yml#L2)). The subsequent channels should be `conda-forge` and `bioconda`.

Once all relevant information has been filled in, open these changes as a PR on distributions (note that it must be opened as a branch on the canonical remote vs. from a forked remote). A full Prepare workflow will run, and any issues with package builds and/or test failures can be addressed from here.

Once the Prepare PR is passing, it can be merged and the new distribution can be added to the following workflows:
- [`cron-prepare-linux`](https://github.com/qiime2/distributions/blob/dev/.github/workflows/cron-prepare-linux.yaml) and, if supported, [`cron-prepare-osx`](https://github.com/qiime2/distributions/blob/dev/.github/workflows/cron-prepare-osx.yaml) (set `platforms` to the available osx architectures for the distro).
- [`release-builds`](https://github.com/qiime2/distributions/blob/dev/.github/workflows/release-builds.yaml) and [`bump-builds`](https://github.com/qiime2/distributions/blob/dev/.github/workflows/bump-builds.yaml).

## Claude plugin
This repository hosts the `rachis-distributions` Claude plugin, which contains the `paired-trials` skill. This walks a developer through either adding/updating/removing an external dependency (paired Language- trials through to Prepare- PRs and cleanup), or testing one or more plugin PRs distro-wide with test-only Language- trials.

To install it in Claude Code from a local clone of this repository:

```bash
claude plugin marketplace add /path/to/your/distributions
claude plugin install rachis-distributions@rachis
```

See the [plugin README](https://github.com/qiime2/distributions/blob/dev/plugins/rachis-distributions/README.md) for other install options and how to edit the skills.

The `weekly-trial-report` skill under `.claude/skills/` is used by the `weekly-trial-report` workflow.

## Building Docker Images locally
Docker images are built and pushed automatically by `release-builds`. If the automated build fails (i.e. the moshpit image running out of disk space on the worker), the image can be built locally as follows.

Edit `EPOCH` within the top level `Makefile` to the current release epoch:

```bash
EPOCH := foo
```

Please ensure that `EPOCH` is a valid release, with a published environment file under 20XX.REL (within this repository).

Note that `DISTRO` is currently set to `moshpit`, but this may need to be changed in the future as additional distributions are released within the rachis ecosystem.

### Docker

Navigate to this repository on your local machine and make sure to have Docker desktop running in the background before running the following (note that you'll need quay.io access):

```bash
# Build the docker image locally
$ make docker
# After inspecting the image, login to quay.io:
$ docker login quay.io
# Then push both latest and version builds up:
$ docker push quay.io/qiime2/DISTRO:latest
$ docker push quay.io/qiime2/DISTRO:20XX.REL
# Build the workshop docker image locally
$ make docker-workshop
# Then push the version build up:
$ docker push quay.io/qiime2/DISTRO-workshop:20XX.REL
# LOGOUT
$ docker logout quay.io
```
