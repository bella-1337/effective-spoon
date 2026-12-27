# Shared web browser

<span class="profile profile-dev">dev</span> <span class="profile profile-browser">browser</span>

[← Back to the Dev environment](README.md)

The optional `browser` profile gives people and agents two MCP tools on the
development gateway that read public web pages after running their JavaScript.
The pages load in [Obscura](https://www.obscura.sh/), a small headless browser,
inside a sandboxed container. Nothing is installed on anyone's computer.
Production does not run it yet (register entry `D2P-025`).

| Tool | Returns |
| --- | --- |
| `browser-read_page` | The page as Markdown, up to 60,000 characters |
| `browser-extract_links` | Up to 500 links or 60,000 characters, one link per line: address, tab, link text. A shortened list says so |

Use it for pages that Xberg returns empty or incomplete because they need
JavaScript. For PDF and Office files, use
[Xberg](../search-extraction-and-caching.md), which this service does not
replace.

## What it cannot do

- **Reach your own computer or private servers.** It runs on the stack host, so
  `localhost` would be the container itself. Private addresses, IP addresses,
  single-word host names, plain `http://`, and other ports are refused.
- **Sign in, click, type, run your scripts, or take screenshots.** Every call
  starts from an empty browser, with no cookies.
- **Get past bot checks.** Such a site returns its check page as the text.

## How it is isolated

The [browser profile diagram](diagrams.md#browser-profile) shows the path.

| Risk | Control |
| --- | --- |
| One person seeing another's pages | Each call gets its own browser process, which ends with the call. Obscura's own MCP server is not used, because it shares one browser between all clients |
| A page reaching internal services | The container is only on the internal `browser-sandbox` network, with `litellm-dev` and the egress proxy. All traffic goes through that proxy, which allows only HTTPS to public addresses |
| Unwanted sites | The same [destination policy](../xberg-egress-policy.md) and deny lists as Xberg |
| A page stealing credentials | The container holds no secret and no volume. It cannot look up outside names, so nothing leaks through DNS |
| A page using up the host | Two pages at a time, a time limit, a memory limit for each page, and the container's own limits |
| Instructions hidden in a page | LiteLLM redacts known prompt-injection phrases from the result. That catches only known wording, so treat page text as untrusted |

The service has no token: the network decides who can call it, and LiteLLM's
keys decide which people can. Never add another service to `browser-sandbox`;
a repository contract refuses it. Obscura states that its JavaScript engine is
[not a substitute for operating system isolation](https://github.com/h4ckf0r0day/obscura/blob/main/SECURITY.md),
which is why the container around it matters.

Presidio does not mask the results, and the site that is read sees the stack's
public IP address. Do not put personal data in an address you ask it to read.

## Start it

1. Start the service, which builds its image, and wait until it is healthy:

    ```sh
    docker compose --env-file .env --env-file .env.optional \
      --profile dev --profile browser up -d --build --wait browser-mcp
    ```

2. Recreate the gateway, which looks for the service once, at start:

    ```sh
    docker compose --env-file .env --env-file .env.optional \
      --profile dev --profile browser up -d --force-recreate litellm-dev
    ```

    Its log then says `Browser (auto: the browser profile is running)`.

3. Grant the tools. A key gets none until it, or its team, is granted
   `browser`. In the Admin UI, edit the key or team and add `browser` under its
   MCP servers. This list replaces the old one, so keep `xberg` if it is there.

## Use it

Point an MCP client at `https://<LITELLM_DEV_HOST>/browser/mcp`, with the
LiteLLM key as the bearer token. To try it without a client:

```sh
curl -sS "https://$LITELLM_DEV_HOST/browser/mcp" \
  -H "Authorization: Bearer $LITELLM_KEY" \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"browser-read_page","arguments":{"url":"https://react.dev/learn"}}}'
```

## Settings

`LITELLM_BROWSER` in `.env` turns the tools on or off, and the `BROWSER_*`
limits in `.env.optional` size the container; see
[Dev environment variables](environment-variables.md#optional-browser-profile).

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `The key is not allowed to access the requested MCP servers` | Grant `browser` to the key or its team |
| No `browser` tools for anyone | The gateway started before the service. Recreate `litellm-dev` |
| `The page could not be loaded` | The site is down or too heavy, or the destination policy refuses it. `docker compose logs xberg-egress-proxy` shows the refused host |
| `The browser is busy` | Two pages were already loading for 15 seconds. Try again |
| `browser-mcp` is unhealthy | It cannot find `xberg-egress-proxy`. Start it with the `dev` profile |
| The text is a bot check or a cookie notice | The site refuses automated browsers. Use its API or another source |

The service logs the tool, host name, and result of each call, never the full
address, which can hold personal data.

## Update Obscura

Change the tag and digest in `browser/Dockerfile`, then check on both arm64 and
amd64 that pages still load (`PAGE_MEMORY_KIB` in `browser/browser_server.py`
depends on the memory Obscura reserves at start), that a private name such as `https://localtest.me/` is refused, and that
two calls do not share cookies. Update the Python packages in
`browser/requirements.in` with the command at the top of that file.
