---
description: >
  Manages git branches, conventional commits, and pull requests in this
  project. Enforces AI disclosure checklists, testing plans, and clean commit
  hygiene. Mandatory whenever creating branches, preparing commits, staging files,
  authoring commit messages, or creating pull requests, even without prompt triggers.
  Triggers: commit, branch, pull request, PR, push, conventional commit.
name: workflow-git
---

# Git Workflow & Pull Request Standards (`workflow-git`)

This skill defines branch management, conventional commit
formatting, and pull request standards for this repository.

## 1. Branch Conventions

Maintain dedicated feature branches for non-trivial tasks:

- **Main Branch**: `quarto-main` remains the primary source branch (`gh-pages`
  hosts published output).
- **Feature Branches**: Prefix with purpose:
  - `feat/<short-description>`: New features or capabilities.
  - `fix/<short-description>`: Bug fixes or issue resolutions.
  - `refactor/<short-description>`: Internal code refactoring.
  - `docs/<short-description>`: Documentation additions or updates.
  - `chore/<short-description>`: Dependency updates, CI, or tool configuration.

## 2. Conventional Commit Standards

Each commit message must follow the Conventional Commits specification:

```text
<type>(<scope>): <short imperative summary>

[optional body explaining problem and solution rationale]

[optional footer, e.g. Closes #123]
```

### Commit Types & Common Scopes

- **`feat`**: A new post, dashboard feature, or site capability.
- **`fix`**: A bug fix (scraper, rendering, theme, or script).
- **`docs`**: Content edits, prose polish, or documentation updates.
- **`style`**: Formatting, layout, or visual CSS/SCSS adjustments.
- **`refactor`**: Internal code restructuring without behavior changes.
- **`test`**: Adding or updating test cases.
- **`chore`**: Tooling, dependency, CI, or agent configuration updates.
- **Common scopes**: `posts`, `teaching`, `jobs`, `harness`, `site`, `pages`,
  `resume`, `ci`, `tooling`.

### Rules for Commit Messages

1. **Imperative Mood**: Use imperative present tense in the subject ("add feature",
   not "added feature" or "adds feature").

2. **Lowercase Subject**: Start the summary with a lowercase letter and no trailing
   period.

3. **State the Reason**: The subject line must state the reason for the change, not only
   the mechanical edit:

   | Write (Why the change exists)                              | Not (Which lines moved)                               |
   | :--------------------------------------------------------- | :---------------------------------------------------- |
   | `fix(jobs): prevent duplicate listings on same-day rerun`  | `fix(jobs): check _job_key before appending`          |
   | `style(posts): hide code line numbers on reference pages`  | `style(posts): set code-line-numbers false in 3 qmds` |

   *Self-check*: Read the subject back and ask whether it explains *why* someone made
   the change. If it only names the edited symbol, rewrite it.

### AI Co-Authorship & Attribution Trailers

When AI coding assistants help generate code or commit diffs, credit them in the commit
footer using standard Git `Co-authored-by` trailers:

```git
feat(posts): publish git cheatsheet

Add copy-ready reference post with line numbers disabled and 900x600 WebP cover.

Co-authored-by: <Assistant Name> <noreply@example.com>
```

## 3. Explicit File Staging (No Blanket Staging)

Always stage files explicitly by path (`git add <file1> <file2>`).
**Never** use blanket staging commands (`git add -A`, `git add .`, or `git commit -am`).
The working tree can contain scratch notes, in-progress edits, or environment files.
Blanket staging adds these untracked files into commits without human review.

## 4. Pre-Commit Verification Gate

Never commit unverified changes. Run the verification pipeline locally:

```bash
# Verify static analysis, types, prose, skills, and tests
uv run poe code-quality

# Verify changed Quarto pages render cleanly when .qmd files changed
uv run poe render-changed

# Verify all git hooks pass via prek
uv run prek run --all-files
```

> [!IMPORTANT]
> **Always Re-Read Files Modified by Hooks**: If formatters or prek hooks change files
> on disk, re-read those files before you make further edits. This step prevents edit
> collisions from shifted line numbers.

## 5. Pull Request Preparation

### Pull Request Structure

1. **Problem & Solution**:
   - Provide a concise description of the underlying problem.
   - Summarize the chosen solution and rationale.
2. **Testing Plan**:
   - Report passed `poe code-quality` and `pytest` results.
   - Report `poe render-changed` results if `.qmd` pages changed.
   - Document any manual browser or preview checks.

### Shell-Safe Outbound CLI Calls (`gh` & `git`)

Do not pass double-quoted inline strings (`--body "... `code` ..."`) when markdown text
contains backticks, `$variables`, or double quotes. The shell evaluates backticks as
command substitutions and damages the text. Always use `--body-file` (or `-F`) with a
file in `.temp/` or a single-quoted heredoc (`<<'EOF'`):

```bash
gh pr create --title "feat(core): add parser" --body-file - <<'EOF'
### Summary
Updated `parse_token` to handle `$HOME` literals safely.
EOF
```

## 6. Continuous Integration (CI) Monitoring After Every Push

Never consider a task complete immediately after running `git push`.
Remote CI environments run on multiple platforms and Python versions.
They often catch environment-specific issues that local machines do not show.

### Post-Push Monitoring Protocol

Immediately after pushing commits to a branch or pull request:

1. **Find the triggered workflow run**:

   ```bash
   gh run list --branch <branch-name> --limit 3
   ```

2. **Watch the workflow until completion**:

   ```bash
   gh run watch <run-id>
   ```

3. **Inspect failures immediately**:
   If any job fails, inspect the failed step logs directly:

   ```bash
   gh run view <run-id> --log-failed
   ```

4. **Remediate and repeat**:
   Reproduce the failure locally.
   Apply the fix, run local verification gates, commit, and push again.
   Monitor CI again until all jobs report green.
