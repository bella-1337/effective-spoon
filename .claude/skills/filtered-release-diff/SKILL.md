---
name: filtered-release-diff
description: Create a clean patch between two refs of this repository (for example a release tag and HEAD) that holds only the topics the user names and leaves out the ones they exclude. Use when asked for a clean, filtered, or partial diff or patch between versions, to port selected changes to a release, or to re-check such a patch.
---

# Filtered release diff

Produce one patch file that applies to the base ref, contains only the wanted
topics, and leaves the repository in a state that passes its own checks.

## Rules

- **Never build or test in the user's checkout.** Use scratch clones. The only
  file written to the checkout is the patch. Do not commit or push it.
- **Start from the base and add what is wanted.** Removing unwanted parts from
  the newer ref leaves remnants behind.
- **Sort by hunk, not by commit or file name.** One commit, file, or even
  paragraph can mix wanted and unwanted topics.
- **An exclusion beats an inclusion.** When a hunk serves both, leave it out and
  tell the user.
- **Keep each change whole.** Take a setting together with its contract check,
  tests, documentation, and changelog entry, or take none of them.
- **When unsure, ask; do not guess.** See [Ask the user](#ask-the-user).

## 1. Settle the scope

Write down the base ref, the target ref, the included topics, and the excluded
topics. Then list what changed:

```sh
git log --oneline --no-merges BASE..TARGET
git log --first-parent --oneline BASE..TARGET
git diff --stat BASE TARGET
```

Read the message and full diff of every hand-written commit. Automated
dependency commits are usually single-topic; the others often are not.

### Find prerequisites

For each wanted change from a mixed commit, list the earlier commits to the same
files that the base does not have:

```sh
git log --oneline BASE..COMMIT^ -- PATH
```

An earlier commit is a prerequisite when the wanted change uses something it
added, such as a function, variable, service, or section. It is not one when it
only touched the same lines. For a prerequisite, include it, adapt the change to
work without it, or ask.

### Write the scope table

Before building, write a table in the scratch directory that accounts for every
change between the refs. Use one row per file, or per hunk in a mixed file:

| Change | Topic | Decision | Reason |
| --- | --- | --- | --- |
| `path/to/file`, first hunk | Wanted topic | in | Named by the user |
| `path/to/file`, second hunk | Excluded topic | out | Excluded by the user |
| `path/to/other` | Not named | unsure | A wanted change needs it |

Do not start building while a row is `unsure`: [ask the user](#ask-the-user),
then set it to `in` or `out`. Update the table whenever the scope changes.

### Ask the user

If anything about the scope or a change is unclear, ask before building, and
again whenever a new doubt comes up. First look for the answer in the
repository; ask only what it cannot tell you.

- **Be very concise:** one short sentence per question, in plain words, with at
  most one more for what you found.
- **Offer two to four sensible options,** each with its effect on the patch in a
  few words. Put the recommended one first and mark it. Use the question tool
  when there is one.
- **Ask related doubts together,** not one at a time.

For example: "FEATURE is not on your list, but a change you want needs it.
Include it?" with the options "Leave both out (recommended)", "Include both",
and "Include only the part that works alone".

Typical doubts:

- a large feature that no topic names, but that a wanted change depends on;
- a wanted topic whose changes exist only as part of an excluded one;
- how far "no references to X" goes: changed lines only, or also unchanged
  context lines, and only this repository or other projects too.

## 2. Build in a scratch clone

`SCRATCH` is a new, empty temporary directory. `PATCH` is the absolute path of
the patch file.

```sh
git clone -q --shared --no-checkout . "$SCRATCH/build"
cd "$SCRATCH/build"
git checkout -q -b filtered BASE
```

1. **Single-topic commits:** `git cherry-pick -n COMMIT`, oldest first. Include
   the follow-up commits that update generated registers.
2. **Files that are wanted whole:** `git checkout TARGET -- PATH`.
3. **Mixed files:** copy only the wanted hunks. In a script, assert that each
   text to replace occurs exactly once, so a miss fails loudly.
4. **Text that mentions an excluded topic:** remove the sentence or bullet, and
   check that what remains is true for the base version.
5. **Changelog:** keep only the entries of included changes.

Stage everything, then write the patch:

```sh
git add -A
git diff --cached --check
git diff --cached --binary --full-index --no-ext-diff --no-textconv --no-color --default-prefix BASE > "$PATCH"
git write-tree
```

- Keep every option of that `git diff` command. Personal Git settings, such as
  `diff.noprefix` or forced colour, otherwise produce a patch that does not
  apply. Note the tree ID for the next step.
- Keep the normal three lines of context. Less context needs
  `--unidiff-zero` and applies by line number, so use it only when the user
  wants context lines gone too, and say so.
- Quote every path separately. zsh does not split an unquoted variable into
  several paths, so files can go missing without an error.
- Before overwriting a patch file, make sure it is one you created.

## 3. Verify

Do this after every rebuild, however small the change.

### Run the check script

Run it from the user's checkout, with the tree ID from the build clone and one
`--exclude` for each excluded topic:

```sh
python3 .claude/skills/filtered-release-diff/scripts/verify_patch.py \
  --base BASE --target TARGET --patch "$PATCH" --tree TREE_ID \
  --exclude 'NAME|OTHER_NAME'
```

It needs `git` and `uv`, works in throwaway clones, and checks that the patch
applies, gives the same tree, names no excluded topic in a changed line, breaks
no links, and passes the repository's own checks. Give each topic all its names:
services, variables, networks, profiles, paths, and images. When a name must
stay, for example in an example that describes the base, narrow the expression
and tell the user.

If a check fails, fix the selection, rebuild, and run the script again until
every check passes. A failure usually means that a change was split from its
contract, test, or register.

### Compare with the scope table

The script ends with what was left out. Every file there needs an `out` row, and
every `out` row must be there. Then look inside the mixed files, since a wanted
hunk can be missing from a file that is listed for another reason. Each version
pin that still differs from TARGET needs a reason too.

### Review for hidden breakage

A patch can apply cleanly, pass the tests, and still be wrong. For every change
that was adapted or taken from a mixed commit, compare it with its original,
showing whole functions. Run this in the build clone:

```sh
git diff -W COMMIT^ COMMIT -- PATH
git diff -W --cached BASE -- PATH
```

Explain every difference between the two. Look for:

- names, settings, or files that exist in TARGET but not in BASE;
- a changed function whose callers were left out, or the other way round;
- checks or error handling that were lost with an excluded hunk;
- text that describes behaviour the filtered version does not have.

When Compose files changed, also render them with copies of the example
environment files, kept outside the clone, naming every profile that exists at
BASE plus those the patch adds:

```sh
docker compose --env-file ENV_COPY --env-file OPTIONAL_ENV_COPY --profile PROFILE config --quiet
```

## 4. Review and report

Read the whole patch once from top to bottom. Then tell the user:

- where the patch is, how many files it changes, and the command to apply it;
- the base and target refs, and the excluded topics, which anyone who adapts the
  patch needs;
- what is included, by topic;
- what was left out, above all anything they might expect to find, and why;
- remaining mentions of an excluded topic, and why they are there;
- which checks ran, their results, and what was not tested, such as starting
  the stack.

When the user changes the scope, update the scope table, rebuild from BASE, run
every check again, and report only what changed.

### Hand over to a diverged target

`git apply` suits only a tree close to BASE. When the user wants the patch on a
version where lines, text, or file names differ, use
[apply-diverged-patch](../apply-diverged-patch/SKILL.md) with the patch file, the
two refs, the scope table, and the excluded topics.

## Do not

- Add names, versions, or findings from one run to this skill.
- Create or move release tags; follow [AGENTS.md](../../../AGENTS.md) for releases.
