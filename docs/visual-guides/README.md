# Visual guides

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the README](../../README.md#documentation)

Interactive pages that show what happens to a request, step by step. Choose a
story, then select **Play** or use the arrow keys. They open in the browser
from this documentation site, or from a checkout by opening the HTML file.

| Guide | For | Shows |
| --- | --- | --- |
| <span class="profile profile-prod">prod</span> [Using the production AI service](prod-user-guide.html) | Anyone who chats in Open WebUI, or uses Claude Code or an app with a key | What the gateway checks, what the AI provider receives, what is recorded, and what happens when an allowance is used up |
| [Inference map](inference-map.html) | Operators and developers | Every request path through the stack, each service by profile, what happens when a part is off or refuses, and behaviour that is easy to miss |

People who try things out on the development gateway have their own guide:
[Dev visual guide](../dev/visual-guide.md).

## What the guides describe

They describe the defaults in this repository. Settings changed in the LiteLLM
or Open WebUI admin pages, such as added models, policies, or who can read
chats, can make a line of a guide wrong for your deployment. **Where this comes
from** on a user guide, and the file name under each step of the map, name the
files behind it.

## Read aloud

**Play** reads each step aloud with an English voice installed on your device.
Turn it off with **Voice**. Without such a voice, the guide moves on after a
reading pause. The pages contain no recordings and load nothing from other
sites.

To change a guide, or to add a new feature to it, see
[Maintain the visual guides](maintaining.md).
