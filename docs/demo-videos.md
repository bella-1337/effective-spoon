# Demo videos

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

Short animated films explain this stack to new users and reviewers. Claude Code
makes each film with the `/motion` command. Every film is a Motion
artifact on claude.ai: scenes drawn in HTML and CSS, with a score. One
subagent makes each film, so several films are made at the same time. Each
film is then exported as an MP4, and `ffmpeg` joins them into one reel in which
every film opens with a title card that shows its name.

This guide covers this stack's films only: every film explains a part of this
repository and takes its facts from the files listed for it.

## Watch the films

Each film runs 30 seconds and also opens the guide or section it explains.

### AI Gateway

<video controls preload="metadata" playsinline width="100%" poster="../assets/videos/ai-gateway.png" src="assets/videos/ai-gateway.mp4"></video>

[Download the MP4](assets/videos/ai-gateway.mp4)

### Xberg Extract and Auto-Index

<video controls preload="metadata" playsinline width="100%" poster="../assets/videos/xberg-extract-and-auto-index.png" src="assets/videos/xberg-extract-and-auto-index.mp4"></video>

[Download the MP4](assets/videos/xberg-extract-and-auto-index.mp4)

### Semantic Cache

<span class="profile profile-dev">dev</span>

<video controls preload="metadata" playsinline width="100%" poster="../assets/videos/semantic-cache.png" src="assets/videos/semantic-cache.mp4"></video>

[Download the MP4](assets/videos/semantic-cache.mp4)

### Policy and Guardrails

<video controls preload="metadata" playsinline width="100%" poster="../assets/videos/policy-and-guardrails.png" src="assets/videos/policy-and-guardrails.mp4"></video>

[Download the MP4](assets/videos/policy-and-guardrails.mp4)

### Using the AI Gateway

<video controls preload="metadata" playsinline width="100%" poster="../assets/videos/using-the-ai-gateway.png" src="assets/videos/using-the-ai-gateway.mp4"></video>

[Download the MP4](assets/videos/using-the-ai-gateway.mp4)

## Requirements

- **Making films:** Claude Code, signed in to a claude.ai account that can
  create artifacts and has the Motion artifact type. The `/motion` command
  creates each film as a private artifact in that account.
- **Stitching the reel:** macOS with `ffmpeg` and `ffprobe` (Homebrew) and
  `swiftc` (Xcode command line tools: `xcode-select --install`). Homebrew's
  `ffmpeg` has no `drawtext` filter, so the stitch script draws the title cards
  with a small AppKit program instead.

## The films

| Film | What it shows | Facts from | Look and colors |
| --- | --- | --- | --- |
| AI Gateway | What the gateway is and what sits around it | [README](../README.md), [ARCHITECTURE.md](../ARCHITECTURE.md) | Blueprint, Cobalt |
| Xberg Extract and Auto-Index | An extract call through the sandbox, then a page cut into chunks, masked, embedded and stored | [Search and document extraction](search-extraction-and-caching.md), [Dev retrieval and caching](dev/retrieval-and-caching.md#pgvector-storage), `diagrams/06-xberg-mcp-sandbox.mmd`, `diagrams/13-xberg-auto-index-flow.mmd`, `diagrams/24-xberg-tool-call-flow.mmd` | Paper cutter, Affinidi |
| <span class="profile profile-dev">dev</span> Semantic Cache | An opted-in question matched to a saved answer, a miss going to the model | [Dev retrieval and caching](dev/retrieval-and-caching.md#development-semantic-response-cache), `diagrams/12-semantic-cache-flow.mmd` | Paper cutter, Affinidi |
| Policy and Guardrails | What a guardrail and a policy are, then the stack's `eu-data-protection` policy and the tool-output screen | `litellm/modules/policies/eu-data-protection.yaml`, `litellm/modules/guardrails/`, [Presidio guardrails](presidio-guardrails.md) | Paper cutter, Cobalt |
| Using the AI Gateway | A developer's five steps: key, settings, request, tier, answer | [Getting started](getting-started.md), [Edge and abuse protection](edge-and-abuse-protection.md), [Data sovereignty](data-sovereignty.md), [Presidio guardrails](presidio-guardrails.md) | Paper cutter, Affinidi |
| Data Sovereignty | Setting `DATA_SOVEREIGNTY_REGION`, only in-region Bedrock, Azure OpenAI and Vertex AI locations wired in, and the gateway refusing to start on an out-of-region location | [Data sovereignty](data-sovereignty.md), `litellm/modules/sovereign_models.py`, `diagrams/01-system-context.mmd` | Paper cutter, Affinidi |
| Claude Routers | The three `claude-router` tiers, the Strands Decider classifying each request, the model per tier, and the local fallback | [Claude routers](claude-routers.md), `diagrams/11-coding-router-flow.mmd`, `diagrams/23-coding-request-path.mmd` | Paper cutter, Affinidi |
| Observability | One request becoming metrics, logs and a trace in Grafana, alerting, and the optional Lens | [Observability](observability.md), `diagrams/03-observability-pipeline.mmd`, `diagrams/15-alerting-flow.mmd`, `diagrams/26-lens-profile.mmd` | Paper cutter, Affinidi |
| Claude Code in VS Code | A key per project folder, `.claude/settings.local.json`, the login prompt turned off, the three routers in the model picker as Haiku, Sonnet and Opus, and a check with `/status` | [Claude Code in VS Code](claude-code-vscode.md), [Claude routers](claude-routers.md), `diagrams/23-coding-request-path.mmd` | Paper cutter, Affinidi |

Data Sovereignty, Claude Routers, Observability and Claude Code in VS Code are
not on the site yet;
each is added as described in
[Publish a film on the documentation site](#publish-a-film-on-the-documentation-site)
once it is exported.

The colors are either the organization's "Affinidi - Mission Control" design
system (black `#000000`, blue `#3464fd`, off-white `#f4f6fb`, cyan `#72f5fa`)
or Cobalt (`#1E3A8A`, `#F6C445`, `#F5F7FA`, `#FF7A6B`). For a new film in the
same series, keep these settings:

- **Style:** Paper cutter: requests and pages are paper cards, cut and stamped
  on a dark cutting mat.
- **Fonts:** Manrope for headings, DM Mono for code and labels.
- **Length:** 30 seconds in six scenes (4, 5, 5.5, 5.5, 5 and 5 seconds), cut on
  the beats of a 120 BPM score.
- **Captions:** each scene has a short step or concept label, a headline, and
  one plain sentence that explains it.

## Make films in parallel with subagents

1. **Choose the films.** Give each film one subject and the files its facts
   come from, as in the table above.
2. **Start one subagent per film, in one request.** Ask the main Claude Code
   session for it, for example:

   > Make the demo films for the semantic cache and for Xberg in parallel: start
   > one subagent per film, and have each run `/motion` with the brief from
   > docs/demo-videos.md.

   Claude Code then starts the subagents in a single message, so they run at
   the same time. Each one makes and fills its own film. One more subagent can
   update this guide's table at the same time, since it needs only each film's
   subject and sources, not the finished film.
3. **Settle the questions in the brief.** On a new film, `/motion` normally asks
   for a style, colors and a length. A subagent cannot show that question card,
   so Motion would choose for itself. To keep the series consistent, every
   brief states all three. Use this brief for each subagent, filling in the
   parts in angle brackets:

   ```text
   /motion <the film's subject, in one or two sentences, and who will watch it>

   Settings, already chosen, so do not ask:
   - Style: Paper cutter (requests and pages are paper cards, cut and stamped on a dark cutting mat).
   - Colors: <Design system 1 (Affinidi - Mission Control) | Cobalt: #1E3A8A, #F6C445, #F5F7FA, #FF7A6B>.
   - Length: 30 seconds. Fonts: Manrope and DM Mono.
   - Each scene: a step or concept label, a headline, and one plain sentence of explanation.

   Facts: read <the files from the table> first, and take every name, setting,
   number and behaviour from them. Invent nothing about the stack. Example data
   (hosts, keys, people, amounts) must be plainly fictional, such as
   llm.example.com.

   Reply with the film's link and one line on anything you could not do.
   ```

4. **Collect the links.** Each subagent replies with its film's link. Films are
   private: others can open one only after it is shared from its page's
   **Share** menu.
5. **Review and correct.** Open each film and check it against its sources. Ask
   for changes in the main session and give the film's link; Claude reads the
   film again and changes only what you asked.

Keep these rules in every brief:

- A film shows only what the stack does. When it explains a general idea
  first, label those scenes as the concept (for example **Concept** and **In
  the stack**), so viewers can tell the two apart.
- Draw plain stand-ins for screens. Never recreate another company's
  interface or logo, the LiteLLM admin UI included.

## Export the films

Motion does not write video files itself. On each film's page, use **Export**
(the download arrow) and choose MP4. The browser saves it to `~/Downloads`
under the film's title. That file name, without its extension, becomes the
film's title card in the reel, so rename a file first if its card should read
differently.

## Publish a film on the documentation site

The site plays small copies of the films from `docs/assets/videos/`. An export
from Motion is about 29 MB; at 30 fps with a constant-quality setting a film
shrinks to about 3 MB and its text stays sharp. Make the copy and its poster
frame (shown before the film plays) with a lowercase, hyphenated name:

```bash
src="$HOME/Downloads/Semantic Cache.mp4" slug=semantic-cache
ffmpeg -i "$src" -vf fps=30 -c:v libx264 -preset slow -crf 28 -pix_fmt yuv420p \
  -c:a aac -b:a 96k -map_metadata -1 -movflags +faststart "docs/assets/videos/$slug.mp4"
ffmpeg -ss 2.5 -i "docs/assets/videos/$slug.mp4" -frames:v 1 -vf scale=1280:-2 \
  "docs/assets/videos/$slug.png"
```

Then add it to this page under [Watch the films](#watch-the-films), and to the
top of the guide or section it explains:

```html
<video controls preload="metadata" playsinline width="100%" poster="../assets/videos/semantic-cache.png" src="assets/videos/semantic-cache.mp4"></video>
```

The two paths are written differently because the site serves each page as a
directory (`docs/<guide>/`). The build rewrites `src` as if it were a link, so
`src` is relative to the Markdown file (`assets/videos/…` in a guide under
`docs/`). It leaves `poster` as written, so `poster` is relative to the
page's address (`../assets/videos/…`). In `README.md`, both start with
`docs/assets/videos/`. Put a Markdown link to the file under the player, such
as `[Download the MP4](assets/videos/semantic-cache.mp4)`: the strict build
checks that link, so a wrong name or a missing file fails the build. A film in
`README.md` or another core guide also goes into its reader version in
`docs-site/human/`.

## Stitch the reel

The script below joins the films into one MP4:

- each film opens with a black card that shows its file name for 3 seconds;
- the card then fades into the film over 1 second, and the film's sound starts
  with its picture;
- every film is fitted to 1920×1080 at 60 fps, with black bars when its shape
  differs, and a film without sound gets silence.

Write the script into `var/`, which Git ignores:

```bash
mkdir -p var/demo-videos
cat > var/demo-videos/stitch-videos.sh <<'STITCH'
#!/usr/bin/env bash
# Stitch videos into one MP4, each opened by a title card with its file name.
#   stitch-videos.sh [-d DIR] [-o OUT] [--list] [FILE ...]
# FILE ...: the films in playing order. Without any, every video in DIR
# modified today, oldest first. -d DIR: folder to scan (default ~/Downloads).
# -o OUT: output (default DIR/today-stitched.mp4). --list: print the films and stop.
# Environment: HOLD (3), FADE (1), W (1920), H (1080), FPS (60).
# Names containing "stitched" are skipped when scanning, so earlier reels are left out.
set -euo pipefail

SRC="$HOME/Downloads" OUT="" LIST_ONLY=0
HOLD="${HOLD:-3}" FADE="${FADE:-1}" W="${W:-1920}" H="${H:-1080}" FPS="${FPS:-60}"
while [ $# -gt 0 ]; do
  case "$1" in
    -d|--dir) SRC="$2"; shift 2 ;;
    -o|--out) OUT="$2"; shift 2 ;;
    --list) LIST_ONLY=1; shift ;;
    --) shift; break ;;
    -*) echo "Unknown option: $1" >&2; exit 2 ;;
    *) break ;;
  esac
done
OUT="${OUT:-$SRC/today-stitched.mp4}"
for n in "$HOLD" "$FADE" "$W" "$H" "$FPS"; do
  case "$n" in ''|*[!0-9]*) echo "HOLD, FADE, W, H and FPS must be whole numbers" >&2; exit 2 ;; esac
done

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

if [ $# -gt 0 ]; then
  for f in "$@"; do
    [ -f "$f" ] || { echo "Not a file: $f" >&2; exit 1; }
    printf '%s\n' "$f"
  done > "$work/files"
else
  find "$SRC" -maxdepth 1 -type f -newermt "$(date +%Y-%m-%d)" ! -iname '*stitched*' ! -name "$(basename "$OUT")" \
    \( -iname '*.mp4' -o -iname '*.mov' -o -iname '*.m4v' -o -iname '*.mkv' -o -iname '*.webm' -o -iname '*.avi' \) \
    -exec stat -f '%m%t%N' {} + | sort -n | cut -f2- > "$work/files"
fi
[ -s "$work/files" ] || { echo "No videos to stitch (none given, none from today in $SRC)" >&2; exit 1; }
if [ "$LIST_ONLY" = 1 ]; then cat "$work/files"; exit 0; fi

# Homebrew's ffmpeg has no drawtext filter, so a small AppKit program draws each title card.
cat > "$work/title.swift" <<'SWIFT'
import AppKit
let a = CommandLine.arguments
let text = a[1], out = a[2], W = Int(a[3])!, H = Int(a[4])!
let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: W, pixelsHigh: H, bitsPerSample: 8,
  samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
NSColor.black.setFill(); NSRect(x: 0, y: 0, width: W, height: H).fill()
let p = NSMutableParagraphStyle(); p.alignment = .center
let s = NSAttributedString(string: text, attributes: [
  .font: NSFont.systemFont(ofSize: CGFloat(H) / 11, weight: .bold),
  .foregroundColor: NSColor.white, .paragraphStyle: p])
let boxW = CGFloat(W) * 0.84
let h = s.boundingRect(with: NSSize(width: boxW, height: CGFloat(H)), options: .usesLineFragmentOrigin).height
s.draw(with: NSRect(x: (CGFloat(W) - boxW) / 2, y: (CGFloat(H) - h) / 2, width: boxW, height: h), options: .usesLineFragmentOrigin)
NSGraphicsContext.restoreGraphicsState()
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: out))
SWIFT
swiftc -O "$work/title.swift" -o "$work/title"

i=0
: > "$work/list.txt"
while IFS= read -r f; do
  i=$((i + 1))
  name="$(basename "$f")"; name="${name%.*}"
  echo "[$i] $name"
  "$work/title" "$name" "$work/t$i.png" "$W" "$H"
  # The film's own sound, or silence when it has none.
  if [ -n "$(ffprobe -v error -select_streams a -show_entries stream=index -of csv=p=0 "$f")" ]; then
    audio="[1:a]"
  else
    audio="[2:a]"
  fi
  ffmpeg -hide_banner -loglevel error -y \
    -loop 1 -framerate "$FPS" -t "$((HOLD + FADE))" -i "$work/t$i.png" \
    -i "$f" \
    -f lavfi -i anullsrc=r=48000:cl=stereo \
    -filter_complex "\
[0:v]format=yuv420p,settb=AVTB[t];\
[1:v]scale=$W:$H:force_original_aspect_ratio=decrease,pad=$W:$H:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=$FPS,format=yuv420p,settb=AVTB[v];\
[t][v]xfade=transition=fade:duration=$FADE:offset=$HOLD[vo];\
${audio}aformat=sample_rates=48000:channel_layouts=stereo,adelay=$((HOLD * 1000)):all=1,apad[ao]" \
    -map "[vo]" -map "[ao]" -shortest \
    -c:v libx264 -preset medium -crf 20 -r "$FPS" -video_track_timescale 90000 \
    -c:a aac -b:a 192k "$work/seg$i.mp4" < /dev/null
  echo "file '$work/seg$i.mp4'" >> "$work/list.txt"
done < "$work/files"

ffmpeg -hide_banner -loglevel error -y -f concat -safe 0 -i "$work/list.txt" -c copy -movflags +faststart "$OUT"
echo "Wrote $OUT"
STITCH
chmod +x var/demo-videos/stitch-videos.sh
```

List the films the script would use. Without file arguments, it takes every
video in `~/Downloads` modified today, oldest first, and skips earlier reels:

```bash
var/demo-videos/stitch-videos.sh --list
```

To set the order, pass the films in playing order. This is the current reel,
with the user's view last:

```bash
d=~/Downloads
var/demo-videos/stitch-videos.sh "$d/AI Gateway.mp4" "$d/Xberg Extract and Auto-Index.mp4" \
  "$d/Semantic Cache.mp4" "$d/Policy and Guardrails.mp4" "$d/Using the AI Gateway.mp4"
```

The reel is written to `~/Downloads/today-stitched.mp4`, and a rerun
overwrites it. Use `-o <file>` to keep an earlier reel, or `-d <folder>` to
scan another folder. `HOLD` (seconds the name shows), `FADE`, `W`, `H` and `FPS`
change the timing and size, for example `HOLD=5 FPS=30`. Encoding takes about
30 seconds for each 30-second film.

## Check the reel

Check the length: it is the sum of the films' lengths plus `HOLD` seconds for
each film. Five 30-second films give 165 seconds:

```bash
ffprobe -v error -show_entries format=duration -of csv=p=0 ~/Downloads/today-stitched.mp4
```

Then confirm the order. A frame from 1 second into each title card shows the
film's name. Film `k` (counting from 0) starts its card at
`k × (HOLD + film length)` seconds:

```bash
for s in 1 34 67 100 133; do
  ffmpeg -hide_banner -loglevel error -y -ss "$s" -i ~/Downloads/today-stitched.mp4 \
    -frames:v 1 -vf scale=480:-1 "var/demo-videos/card-$s.png"
done
```

## Troubleshooting

- **`swiftc: command not found`:** install the Xcode command line tools with
  `xcode-select --install`.
- **No videos to stitch:** the files were not modified today. Pass them
  explicitly, or use `-d` for the right folder.
- **A film fails to decode:** `ffmpeg` stops on that file and names it.
  Export the film again, or stitch the others without it.
