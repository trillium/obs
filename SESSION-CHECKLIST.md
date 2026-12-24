# Session Checklist

No uncommitted local changes left behind. Run the start routine at every
session start and the end routine at every session end.

## Start

1. `git fetch` + `git status --short` — know what's dirty before touching anything
2. `git stash list` — rescue or drop leftover stashes, don't let them rot
3. `git branch -vv` — prune dead branches / worktrees
4. `bd ready` — pick up tracked work instead of freelancing
5. OBS sanity (if streaming): `scripts/obs status` — confirm on-air state,
   current scene, and that the scene file on disk matches live
   (`scenes/` is symlinked into the OBS config, so disk == OBS config)

## End (mandatory — work is NOT done until `git push` succeeds)

1. `git status --short` — triage everything:
   - Code / docs / scenes → commit (split code vs scenes when both are dirty)
   - Giants (`pii_mask/`, `obs-aitum-multistream/`, build output) → NEVER
     straight-commit; decide gitignore vs LFS vs submodule first
   - Machine-local (`.beads/`, `.claude/`, `.runtime/`, `__pycache__/`,
     `.env` files) → must be ignored, not committed
2. Quality gates if code changed — tests, linters, builds
3. `bd sync` + update issue status (close finished, file follow-ups)
4. `git pull --rebase` then `git push` — resolve conflicts, retry until pushed
5. `git status` MUST show clean / up to date with origin
6. Clean up: clear stashes, prune dead branches
7. Hand off: context for next session

## Live-show rule

While on air: doc/ignore-list level writes only. No rebase, no push, no
mass-commits, no scene-file churn beyond the fix viewers asked for. Queue
the heavy sync for the moment the stream ends.
