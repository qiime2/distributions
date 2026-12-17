# Adding a plugin to a distro (dependency mode)

Adding a plugin to one or more existing distros. There are two cases:
- **new plugin**: not in `data.yaml` yet (e.g. `q2-rgi` into pathogenome);
- **existing plugin**: already in one or more distros, now going into another (e.g. `q2-vizard`, already in qiime2, qiime2-arm, moshpit and pathogenome, into tiny).

This is a branch of dependency mode: read it alongside `dependency-update.md`, which still applies except where this file says otherwise. The section names match SKILL.md's steps.

## Order of operations

1. **Plugin readiness** (step 1): the plugin's default branch holds the code to ship, and its recipe is set up for the target distros' platforms.
2. **`data.yaml` PR** (step 1): opened first. It adds the entry (new plugin) or the target distros (existing plugin), and updates `primary_distro` if needed (see "Primary distro check"). The trials don't read `data.yaml`; they build the rachis packages listed in the seed file. So step 3 doesn't wait for this PR, but it must merge before the Prepare- PRs do (step 8).
3. **Local solve** (step 2) of the plugin's external dependencies.
4. **Trials** (step 3): one Prepare- trial per row, adding the plugin's dependencies and a placeholder pin for the plugin to the seed file.
5. **Fixes and re-runs** (steps 4–6) until every trial is green.
6. **Merge** (step 8): the `data.yaml` PR if it hasn't merged yet, then the Prepare- PRs.
7. **ci-dev PR** (step 8), only if `primary_distro` changed: a PR in the plugin's repo that points its `ci-dev` workflow at the new primary distro. Merge it only after every trial has passed.

## Intake (step 0)

Also collect:
- The plugin's repo (`org/repo`), its default branch, and the conda package name (normally the repo name, e.g. `q2-rgi`).
- The target distros. Each must already have an `<active_epoch>/<distro>/passed/` directory.
- Existing plugin: its current `data.yaml` entry (`distros`, `primary_distro`).
- Whether any other existing plugin needs changes too (e.g. one that will depend on this plugin). Those get paired `Language-` branches as normal.

**Primary distro check.** `primary_distro` should always be the smallest distro the plugin is in, in this order: `tiny`, then `qiime2`, then `moshpit` or `pathogenome`. `qiime2-arm` and `test` are never primary. Work out the plugin's full distro list after this change and pick the smallest. For a new plugin, that's its `primary_distro`. For an existing plugin, compare it with the current one: if it's different (q2-vizard into tiny moved it from `qiime2` to `tiny`), the `data.yaml` PR changes it, and the run gains the ci-dev PR (step 8). If the developer or the plugin's maintainers want a different primary distro, check with Liz first.

**The change set** is the plugin's external `run:` requirements from its conda recipe: packages that aren't rachis packages (`data.yaml` `packages`) and aren't already pinned in every target distro's seed file. Look up versions in the channels' repodata as in `dependency-update.md`. For an existing plugin, its other distros' seed files show which versions already work. A requirement that's already pinned stays at that pin unless the plugin needs a different version. Then it's a dependency update, and part (b) of "Affected distros" applies.

**Rows.** The plugin being added has no `Language-` branch: trials build it from its default branch. So a target distro's rows are seed-only Prepare- rows, unless another plugin in that distro has a `Language-<paired-description>` branch; then they're paired rows. Distros brought in only through part (b) follow the normal rules. The distros the plugin is already in get no rows from the addition itself.

At checkpoint 0 also show the proposed `data.yaml` change, the primary distro decision (current → new, or unchanged), and the change set.

## Step 1: Plugin readiness and the `data.yaml` PR

Do this before step 1 of SKILL.md (paired branches for other plugins, if there are any).

**Readiness** (read-only checks on the plugin's default branch; report anything missing to the developer, who fixes it in the plugin repo through its normal review):
- The code to ship is merged on the default branch.
- Every external dependency in the recipe is templated (`dep {{ dep }}`), the same rule as step 1 of dependency mode.
- `pip` is in the recipe's `host:` requirements if any target distro has an `osx-arm64` platform (e.g. tiny).
- New plugin: it has a `ci-dev` workflow calling `lib-ci-dev`, with `distro:` set to the `primary_distro`. (An existing plugin whose primary distro changes gets its update in the ci-dev PR at step 8, not now.)

**`data.yaml` PR.** For a new plugin, generate the entry, inserted in alphabetical order by `name` into `packages`:

```yaml
- name: <plugin>
  repo: <org>/<repo>
  distros: [<distro>, ...]
  primary_distro: <primary-distro>
```

For an existing plugin, add the target distros to its `distros` list, in the order of the top-level `distros:` list, and change `primary_distro` if the check says so. Example (q2-vizard into tiny):

```diff
-  distros: [qiime2, qiime2-arm, moshpit, pathogenome]
-  primary_distro: qiime2
+  distros: [tiny, qiime2, qiime2-arm, moshpit, pathogenome]
+  primary_distro: tiny
```

Give the developer a script, `open-data-yaml-pr-<paired-description>.sh`, built like the step 3 script (preflight, branch from `<remote>/dev`, sha256 check of the dev `data.yaml`, `git diff`, pause before commit). The branch is `data-yaml-<paired-description>`. Commit message and PR title: `NEW: add <plugin> to <distro> distro` for a new plugin, or `PREP: add <plugin> to <distro> in data.yaml` for an existing one (list all target distros). The PR body says whether `primary_distro` changed. This PR changes no seed file, so it runs no trial.

**CHECKPOINT 1 (adding a plugin):** Report the readiness checks, all passing. The developer pastes the `data.yaml` PR URL; confirm read-only that its diff is exactly the generated change. Step 3 can go ahead without waiting for it to merge. Record in the tracker that it has to merge before step 8's Prepare- merges.

## Step 2: Local solve

As in `dependency-update.md`. The plugin itself isn't in the dep-check file: it's a rachis package, so it's removed like the others. The solve proves that its external dependencies fit the distro.

## Step 3: Seed-file content and PR bodies

For each target distro's seed file, apply the change set as in dependency mode, and also add a placeholder pin for the plugin, in sorted order:

```
- <plugin>=<active_epoch>.0.dev0
```

The trial builds the plugin from its default branch, and the bot commits the resolved version back. If the build's version is exactly `<active_epoch>.0.dev0` (no commits since the dev tag, as with q2-vizard), the line stays as it is.

At the pauses, `git diff` shows the change set lines plus this one plugin line. That's the one exception to "no rachis plugin changes" in SKILL.md step 3.

Prepare- PR body: which plugin is being added (new or existing), plus links to the `data.yaml` PR, the plugin repo, and any paired branches and feature PRs.

## Fixes (step 5)

- **A failure in the plugin being added:** the fix goes to the plugin's default branch through a normal PR in its repo. No `Language-` branch is needed. Once that PR merges, re-run the row's trial (step 6) and check in the build log that it built the fixed commit.
- **A failure in another plugin** (e.g. a conflicting pin): handle it as in SKILL.md step 5. The row becomes paired ("Seed-only rows that fail" in `dependency-update.md`).

## Step 8: Prepare- PRs and the ci-dev PR

As in dependency mode, with these additions.

**Before the Prepare- PRs merge**, the `data.yaml` PR must be merged. If it isn't yet, the developer merges it first. Confirm read-only that `data.yaml` on `<remote>/dev` has the intended entry.

**At checkpoint 8**, also confirm read-only for each row:
- the trial built the plugin: the run has a `(Conda Channel) Rebuilt packages-<plugin>-<platform>` artifact;
- the row's `passed/rachis-<distro>-<platform>-conda.yml` lists the plugin, and the seed pin is either the placeholder or a real build version.

**ci-dev PR** (only if `primary_distro` changed). Prepare it once every trial is green. Generate the change as a patch against the plugin's canonical `dev`: in `.github/workflows/ci-dev.yaml`, the `distro:` input to `lib-ci-dev` changes to the new primary distro, and nothing else. Save it as `ci-dev-distro-<paired-description>.patch`. Give the developer the commands, filled in:

```bash
cd <path-to-plugin-repo>
git fetch <canonical-remote>
git checkout -b ci-dev-distro-<paired-description> <canonical-remote>/dev
git apply --check <working-dir>/ci-dev-distro-<paired-description>.patch
git apply <working-dir>/ci-dev-distro-<paired-description>.patch
git diff
git commit -am "CI: change CI distro to <new-primary-distro>"
git push <fork-or-canonical-remote> ci-dev-distro-<paired-description>
```

Then `gh pr create --repo <org>/<repo> --base dev --title "CI: change CI distro to <new-primary-distro>" --body-file - <<'EOF' ... EOF` with the org PR template, linking the `data.yaml` PR. Example: qiime2/q2-vizard#116 changed `distro: qiime2` to `distro: tiny`. The developer merges it only after every trial has passed. In the q2-vizard run it merged right after the Prepare- PRs.

**CHECKPOINT 8 (adding a plugin, primary distro changed):** Confirm read-only that the ci-dev PR is merged, that its diff is only the `distro:` line, and that it merged after the last green trial.

## Abandoning (step 9)

If the work stops before the Prepare- PRs merge and the `data.yaml` PR has already merged, ask the developer whether to keep the change (if the plugin is coming back next cycle) or revert it with a PR (this includes reverting a `primary_distro` change). Don't open the ci-dev PR, or close it if it's open. Record the decision in the tracker. Add `open-data-yaml-pr-<paired-description>.sh` and `ci-dev-distro-<paired-description>.patch` to the cleanup files list, and the `data-yaml-<paired-description>` and `ci-dev-distro-<paired-description>` branches if GitHub didn't delete them on merge.
