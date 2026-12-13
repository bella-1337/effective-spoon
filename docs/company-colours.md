# Match the documentation site to company colours

<span class="profile profile-docs">docs</span>

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

This guide is for agents asked to give the documentation site a company's
look: its name, logo, and colours. Follow it step by step. The reference for
every setting is [Branding and themes](documentation-site.md#branding-and-themes).

A real brand turns the reader's [theme switcher](documentation-site.md#theme-switcher)
off: the site then shows only the company's colours. That is intended, so do
not try to keep the menu.

## What to ask for first

Get these from the user, or from a brand guide they give you. Do not guess
colours from a screenshot and do not download a logo from the web without the
user's consent: they must be licensed to use the files.

| Input | Example | Needed for |
| --- | --- | --- |
| Company name | `Acme` | `company_name`; the site becomes **Acme AI Gateway** |
| Primary brand colour, as hex | `#7a0019` | Header and tabs |
| Secondary or highlight colour, as hex | `#ffb81c` | Hover, focus, and dark-mode links |
| Logo for light backgrounds, logo for dark backgrounds, favicon | SVG preferred | Header logo and browser tab |

A brand guide often names more colours. Use only these two for the site; a
third colour makes the pages look busy.

## Steps

1. **Create the brand directory.** Use `branding/<company-slug>/`, for
   example `branding/acme/`, with `logo.svg`, `logo-dark.svg`, and
   `favicon.svg` (PNG, WebP, or JPEG also work; the favicon may be ICO).
   Render the PNG copies that LiteLLM needs, as in
   [Corporate branding assets](../branding/README.md). Do not edit
   `branding/foo-bar/` in place: it is the repository's placeholder, and the
   site treats it as no brand at all.

2. **Point the site at it.** In `docs-site/branding.toml` set
   `company_name`, `assets_dir`, and `theme`. Pick the preset whose colour
   is closest to the primary brand colour, so that anything `theme.css` does
   not set still matches:

   | Brand colour family | Preset |
   | --- | --- |
   | Blue, navy | `sky` or `indigo` |
   | Cyan, slate | `slate` |
   | Teal, aqua | `teal` |
   | Green | `emerald` or `lime` |
   | Yellow, gold, orange, brown | `amber` |
   | Red, crimson, pink | `rose` |
   | Purple, violet | `violet` or `fuchsia` |
   | Black, grey, or no clear colour | `graphite` |
   | Black and white, highest contrast for readers who need it | `contrast` |

   Set `BRAND_COMPANY_NAME` and `BRAND_ASSETS_DIR` in `.env.example` to the
   same values: a repository test fails when they differ from
   `branding.toml`, and the gateways use them. Then run
   `./scripts/maintenance.py doctor` to see that the local `.env` agrees too.

3. **Write `theme.css` in the brand directory.** Start from this template
   and replace each colour as the table below says:

   ```css
   /* Acme colours for the documentation site. */
   :root,
   [data-md-color-scheme="default"] {
     --md-primary-fg-color: #7a0019;            /* header and tabs */
     --md-primary-fg-color--light: #9b1c35;
     --md-primary-fg-color--dark: #4f0010;
     --md-accent-fg-color: #b8860b;             /* hover and focus */
     --md-accent-fg-color--transparent: #b8860b1a;
     --md-typeset-a-color: #7a0019;             /* links */
     --docs-bg-line: #7a001909;                 /* page texture */
     --docs-bg-glow-1: #ffb81c14;
   }
   [data-md-color-scheme="slate"] {
     --md-hue: 348;                             /* hue of the primary colour */
     --md-default-bg-color: #160609;            /* page background */
     --md-primary-fg-color: #2d0008;
     --md-primary-fg-color--light: #4f0010;
     --md-accent-fg-color: #ffb81c;
     --md-accent-fg-color--transparent: #ffb81c1a;
     --md-typeset-a-color: #ffcc4d;
     --docs-bg-line: #ffb81c0a;
     --docs-bg-glow-1: #7a00192e;
   }
   ```

   | Variable | Paints | Light mode | Dark mode |
   | --- | --- | --- | --- |
   | `--md-primary-fg-color` | Header and tab bar | The primary brand colour | The primary colour darkened to near black |
   | `--md-primary-fg-color--light`, `--dark` | Header hover and borders | One step lighter and darker than the primary | The same, from the dark value |
   | `--md-primary-bg-color` | Text and icons on the header | Leave unset (`#f8fafc`) unless the primary colour is light, such as yellow; then set a near-black colour | The same |
   | `--md-accent-fg-color` | Hover, focus, active tab underline | The secondary colour, darkened if needed | The secondary colour as it is, or lightened |
   | `--md-accent-fg-color--transparent` | Highlight backgrounds | The accent with `1a` appended | The same |
   | `--md-typeset-a-color` | Links in the text | A brand colour dark enough for white paper | A brand colour light enough for the dark background |
   | `--md-default-bg-color` | Page background | Leave unset (white) | Near black with a trace of the brand hue |
   | `--md-hue` | Hue of Material's dark-mode greys | Not used | The primary colour's hue in degrees, 0 to 360 |
   | `--docs-bg-line`, `--docs-bg-glow-1` | The faint page grid and corner glow | Brand colour with alpha `09` and `14` | Brand colour with alpha `0a` and `2e` |

   Only set what you need. Write plain `#rrggbb` or `#rrggbbaa` values, or
   `var(--name)` of a variable set in the same file, so that `theme-check`
   can judge them.

4. **Check contrast.** Run:

   ```sh
   ./scripts/maintenance.py docs theme-check
   ```

   It judges every preset and, because `branding.toml` now names your
   directory, your `theme.css` on top of its preset, in light and dark mode:
   links, body text, and header text need 4.5:1 (WCAG AA), the accent 3:1.
   For each `FAIL`, change the colour, not the check:
   - A link or accent that is too light on white: lower its lightness in
     steps of about 5 % in HSL, keeping the hue, until it passes.
   - A dark-mode link that is too dark: raise its lightness the same way.
   - Header text that fails: the primary colour is too light; darken it, or
     set `--md-primary-bg-color` to near black.

   When the exact brand colour cannot pass as a link colour, keep it for the
   header and use the nearest passing shade for links. Tell the user which
   colours you changed and why.

5. **Look at it.** Run `./scripts/maintenance.py docs serve` and open the
   home page and a long guide, such as
   [First deployment](getting-started.md). Switch between light and dark
   mode with the header toggle and check the header, tabs, links, the hover
   colour, admonitions, code blocks, and the logo in both modes. The site
   shows no theme menu now; if it still does, `branding.toml` still holds
   the placeholders.

6. **Test and record.** Run the unit tests, which also re-check every
   preset, and record the change in `CHANGELOG.md` under **Unreleased**:

   ```sh
   uv run --no-project --with-requirements scripts/requirements.txt python3 -m unittest discover -s scripts/tests
   ```

## Rules

- Change only the brand directory, `docs-site/branding.toml`, and
  `.env.example`. Do not edit the presets in
  `docs-site/assets/stylesheets/themes/` or `extra.css` for one company:
  they are shared by every deployment.
- Commit the brand directory. CI, GitHub and GitLab Pages, and the `docs`
  image read it from the repository, not from `.env`.
- Load nothing from another origin. The site's Content Security Policy
  blocks web fonts and images on other hosts; inline them as `data:` URLs
  or use fonts the reader already has.
- Each brand file must be a regular file, not a link, and at most 1 MiB.

## Report back

End with a short summary for the user: the brand directory and files you
added, the preset you chose, every colour you set with its contrast ratios
from `theme-check`, and any brand colour you had to adjust to pass.
