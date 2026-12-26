# Maintain the visual guides

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the visual guides](README.md). Run all commands from the repository root.

Read this when you add or change a feature that the [visual guides](README.md)
show. The guides are plain HTML, CSS, and JavaScript in `docs/visual-guides/`,
without a build step or a package: edit a file and reload the page.

## When you add a feature

| Your change | Update |
| --- | --- |
| Changes what an end user sees, sends, or should watch out for in production | `assets/prod-guide.js` |
| The same on the development gateway | `assets/dev-guide.js` |
| Adds, removes, or renames a Compose service or profile | Run `generate visual-guides`, then `NODES` or `PROFILES` in `assets/map-paths.js`, and a path that uses the service |
| Adds or changes a request path, a refusal, or a fallback | `PATHS` in `assets/map-paths.js` |
| Adds a new kind of client or outside service | `NODES` and `OUTSIDE` in `assets/map-paths.js` |
| Has behaviour that would surprise an operator | A note in `assets/map-notes.js` |
| Changes only image versions, or adds a dashboard or a script | Nothing |

Most features belong only on the map. Change a user guide only when its reader
would act differently.

## Steps

1. Make the feature change first. The guides take their facts from the
   configuration and code, not from a plan.
2. Update the service list, which the map reads:

    ```sh
    ./scripts/maintenance.py generate visual-guides
    ```

3. Edit the files that the table above names.
4. Check the guides, then open the pages you changed and play each story, in
   light and dark mode and at phone width:

    ```sh
    node scripts/tests/visual_guides_check.mjs
    ./scripts/maintenance.py generate visual-guides --check
    open docs/visual-guides/inference-map.html   # xdg-open on Linux
    ```

5. Ask someone who did not write it, or a subagent without your context, to
   check each changed sentence against the files it names, and to say what the
   pictures show without reading the captions.
6. Build the site with `./scripts/maintenance.py docs build`, and record the
   change in the [changelog](../../CHANGELOG.md).

## The files

| File | Holds |
| --- | --- |
| `prod-user-guide.html`, `dev-user-guide.html`, `inference-map.html` | The pages: only their frame and the list of scripts |
| `assets/prod-guide.js`, `assets/dev-guide.js` | The words, sources, and picture of each user guide |
| `assets/guide.js`, `assets/guide.css` | The player and look that both user guides share |
| `assets/map-paths.js` | Where each service sits on the map, the profiles, the conditions, and every path |
| `assets/map-notes.js` | The notes on the **Nooks** tab |
| `assets/map-services.js` | The services, generated from the Compose files; never edit it |
| `assets/map.js`, `assets/map.css` | Drawing and playing the map |
| `assets/narration.js` | Reading aloud, and how to pronounce product names and abbreviations |

## Name a source for every step

Each step and note names its source as `'file|exact text'`. The text is a short
piece of one line in that file, copied exactly, that supports what the step
says:

```js
src:['litellm/config.base.yaml|store_prompts_in_spend_logs: false']
```

`generate visual-guides --check` fails when the file no longer contains the
text. Then read the changed file first, correct the step if the fact changed,
and only then update the source. A source shows where a fact comes from; it does
not prove that the sentence is right, so step 5 above still matters. Prefer
configuration and code to another guide.

## Change a user guide

A guide is one `GUIDE` object: `choice` lists its stories, `steps(pick)` returns
a story's steps, and `scene(pick, index, step)` returns the picture as SVG on a
1000 x 460 canvas.

- **Write for someone who does not run the stack.** Plain words, no container
  names or jargon, at most 36 words a step, 2 or 3 stories, and 4 to 6 steps.
- **State privacy exactly.** Say what is not protected, and never promise more
  than the configuration does. Say "can" for something optional.
- **Keep each thing in one place.** Parts are groups with `data-part="name"`. A
  step's `focus` lists the parts to show brightly; the others fade.
- **Move the message.** `card` is the reader's message: its text (at most 15
  characters), where it stops (`at`), and the points it passes (`via`).
- **Use the colour variables**, such as `var(--ink)`, so dark mode works.

## Add a path to the map

A path is one entry in `PATHS`. Copy the nearest one. It has an `id`, a name
`n`, a summary `s`, the profiles it needs (`need`), the conditions a reader can
switch (`c`, from `CONTROLS`), and `run`, which adds the steps in order. Every
service on it must be in `NODES`. When a service it needs is off, the map ends
the path there and says why, so do not write that step yourself.

A service needs a free place on the map: `NODES` gives its column, row, role,
and optionally its height. The check reports overlapping boxes, services that no
path uses, and paths whose own profiles do not start what they need.

## Pronunciation

The voice reads `spoken()` in `assets/narration.js`. When it misreads a new name,
add the abbreviation to `AC` and `W`, a replacement for a product name, or an
`EXACT` entry for a whole line. Do not add recordings: they make the site large,
and the voice's licence may not allow publishing them.

## What the tests cover

`scripts/tests/test_visual_guides.py` runs with the other unit tests. It fails
when the service list or a source is out of date, a page loads something from
another site, or a story or path is incomplete. The last check needs Node.js and
is skipped without it, so run `node scripts/tests/visual_guides_check.mjs`
yourself. No test can tell that a feature is missing from a guide, or that a
picture is clear; the table and steps above are for that.
