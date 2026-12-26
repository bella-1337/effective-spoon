"""Make Open WebUI's model list per person while Entra tokens are forwarded.

Open WebUI keeps one model list for all users and replaces it whenever anyone
loads theirs. LiteLLM returns a different list for each person, so a chat then
fails with "Model not found" once someone with other models has loaded a list,
and a person without any models is shown the previous person's.

This edits three lines of the image before Open WebUI starts: the internal
lists that find a model's connection keep what they know, and a person whose
own list is empty gets an empty list. Access is not decided here; LiteLLM checks
the person's token on every request.

compose.optional.yml runs it only while tokens are forwarded. It stops the
container when a line is missing or ambiguous, so check it at every Open WebUI
upgrade. See docs/open-webui.md#give-people-models.
"""

import sys
from pathlib import Path

PACKAGE = Path("/app/backend/open_webui")
EDITS = (
    (
        "utils/models.py",
        "            base_models = request.app.state.BASE_MODELS\n\n    # deep copy the base models",
        "            base_models = []\n\n    # deep copy the base models",
    ),
    (
        "utils/models.py",
        "        request.app.state.MODELS = models_dict\n\n    return models\n",
        "        request.app.state.MODELS = {**request.app.state.MODELS, **models_dict}\n\n    return models\n",
    ),
    (
        "routers/openai.py",
        "        request.app.state.OPENAI_MODELS = models\n",
        "        request.app.state.OPENAI_MODELS = {**request.app.state.OPENAI_MODELS, **models}\n",
    ),
)


def apply(package: Path) -> int:
    """Apply every edit, or none; return how many were new."""
    sources: dict[Path, str] = {}
    changed = 0
    for name, old, new in EDITS:
        path = package / name
        source = sources.get(path)
        if source is None:
            source = path.read_text(encoding="utf-8")
        if source.count(old) == 1 and new not in source:
            source = source.replace(old, new)
            changed += 1
        elif source.count(new) != 1 or old in source:
            raise ValueError(f"{name} does not match this Open WebUI version")
        sources[path] = source
    for path, source in sources.items():
        path.write_text(source, encoding="utf-8")
    return changed


def main() -> int:
    try:
        changed = apply(PACKAGE)
    except (OSError, ValueError) as error:
        print(f"per-user model list: {error}; see docs/open-webui.md#give-people-models", file=sys.stderr)
        return 1
    print(f"per-user model list: {'applied' if changed else 'already applied'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
