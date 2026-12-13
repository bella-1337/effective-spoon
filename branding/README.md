# Corporate branding assets

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

LiteLLM brands its Admin UI, API docs, and notification email only through its
own environment variables. This stack sets those variables from `.env` and adds
no UI patches, injected stylesheets, or extra services.

| LiteLLM setting | Branded surface | Licence |
| --- | --- | --- |
| `UI_LOGO_PATH` | Admin UI sidebar logo (light mode) | Open source |
| `UI_LOGO_PATH_DARK` | Admin UI sidebar logo (dark mode) | Open source |
| `LITELLM_FAVICON_URL` | Admin UI browser-tab icon | Open source |
| `DOCS_TITLE`, `DOCS_DESCRIPTION` | Swagger API docs at `/` | LiteLLM Enterprise |
| `EMAIL_LOGO_URL`, `EMAIL_SUPPORT_CONTACT`, `EMAIL_SIGNATURE`, `EMAIL_SUBJECT_*` | Invitation and key emails | LiteLLM Enterprise |

`BRAND_ASSETS_DIR` is mounted read-only at `/app/branding` in both LiteLLM
containers. A logo or favicon value is either a file under `/app/branding` or
an `https://` URL. LiteLLM serves local files only when they are PNG, JPEG, GIF,
WEBP, or ICO images, and falls back to its own image otherwise. Host SVG
artwork at an `https://` URL if you need vector images.

LiteLLM serves `LITELLM_FAVICON_URL` at `/get_favicon`, while its Admin UI also
links the bundled `/favicon.ico`. Traefik sends `/favicon.ico` to
`/get_favicon` on both gateway hosts, so browsers show the configured favicon.

LiteLLM has no setting for the page title, login heading, colours, or fonts, so
those keep the LiteLLM defaults.

The optional Open WebUI chat interface uses only the name:
`BRAND_COMPANY_NAME` becomes `<name> AI Chat (Open WebUI)`. Its licence forbids
replacing the Open WebUI logo and favicon in a deployment of more than 50
users, so the images in this directory are not used there. See
[Open WebUI branding](../docs/open-webui.md#branding).

<span class="profile profile-docs">docs</span> The documentation site, on Pages
and in the optional `docs` image alike, uses the logo, dark logo, and favicon
images (SVG first) and an optional `theme.css` from the directory that
`docs-site/branding.toml` names, and is named `<company_name> AI Gateway`.
Keep that file in step with `BRAND_COMPANY_NAME` and `BRAND_ASSETS_DIR`. See
[Branding and themes](../docs/documentation-site.md#branding-and-themes), and
[Match the documentation site to company colours](../docs/company-colours.md)
for a step-by-step guide.

## `foo-bar/` example

| File | Use |
| --- | --- |
| `logo.svg`, `logo-dark.svg`, `favicon.svg` | Editable sources of the placeholder FB mark, also used as they are by the documentation site. |
| `logo.png`, `logo-dark.png`, `favicon.png` | Images served by LiteLLM, rendered from the SVG sources. |

Regenerate the PNG files after editing an SVG source:

```sh
rsvg-convert -w 744 branding/foo-bar/logo.svg -o branding/foo-bar/logo.png
rsvg-convert -w 744 branding/foo-bar/logo-dark.svg -o branding/foo-bar/logo-dark.png
rsvg-convert -w 64 -h 64 branding/foo-bar/favicon.svg -o branding/foo-bar/favicon.png
```

The Foo-Bar name and FB mark are placeholders created for this repository.
Replace them with assets your organisation is licensed to use.
