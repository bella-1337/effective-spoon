"""Keep the stack's credentials in a SOPS-encrypted file instead of .env."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NoReturn, Sequence

import maintenance_common as common
from maintenance_common import (
    ENCRYPTED_SECRETS_FILE,
    LOG,
    command_exists,
    decrypt_secrets,
    encrypted_secret_names,
    env_file_is_present,
    env_or_dotenv,
    fail,
    run_main,
    write_private_file,
)

USAGE = f"""Usage: scripts/maintenance.py secrets COMMAND [OPTIONS]

Keep the stack's credentials in {ENCRYPTED_SECRETS_FILE}, encrypted with SOPS.
maintenance.py decrypts them in memory for each Compose command. They take
precedence over .env and .env.optional; an exported variable wins over both.

Commands:
  status
      List the credentials that are encrypted and those still in plaintext
      in .env and .env.optional, by name only. Needs no key.

  encrypt (--age RECIPIENT | --kms ARN)... [--remove-plaintext]
      Create {ENCRYPTED_SECRETS_FILE} from the credentials in .env and
      .env.optional, then decrypt it again to prove it is readable. Refuses
      to replace an existing file. With --remove-plaintext, also empty those
      values in the two env files; keep the decryption key backed up.

  edit
      Open the decrypted credentials in $EDITOR through sops, and encrypt
      them again on save.

  run -- COMMAND [ARGUMENT...]
      Run a command, such as a plain `docker compose`, with the decrypted
      credentials in its environment.

  help
      Show this help text.
"""

ENV_FILES = (".env", ".env.optional")
# A setting is a credential by the end of its name.
CREDENTIAL_NAME = re.compile(
    r"[A-Z][A-Z0-9_]*(?:PASSWORD|SECRET|SECRET_KEY|API_KEY|MASTER_KEY|ACCESS_KEY|ACCESS_KEY_ID|TOKEN|LITELLM_KEY)"
)
OTHER_CREDENTIALS = frozenset({"LITELLM_LICENSE", "GRAFANA_TEAMS_WEBHOOK_URL"})
ASSIGNMENT = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")


def usage_error(message: str) -> NoReturn:
    LOG.error(f"ERROR: {message}\n")
    print(USAGE, file=sys.stderr, end="")
    raise SystemExit(2)


def is_credential(name: str) -> bool:
    return name in OTHER_CREDENTIALS or CREDENTIAL_NAME.fullmatch(name) is not None


def plaintext_credentials(path: Path) -> list[str]:
    """Names of the credentials that have a value in an env file."""
    if not env_file_is_present(path):
        return []
    names: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = ASSIGNMENT.match(line)
        if match and is_credential(match[1]) and match[2].strip() not in {"", "''", '""'}:
            names.append(match[1])
    return list(dict.fromkeys(names))


def without_values(content: str, names: set[str]) -> str:
    """Empty the named assignments and keep every other line as it is."""
    lines = []
    for line in content.splitlines(keepends=True):
        match = ASSIGNMENT.match(line.rstrip("\r\n"))
        lines.append(f"{match[1]}=\n" if match and match[1] in names else line)
    return "".join(lines)


def replace_private_file(path: Path, content: str) -> None:
    """Replace a file in one step, so an interruption leaves the old one."""
    descriptor, name = tempfile.mkstemp(prefix=f"{path.name}.", dir=path.parent)
    os.close(descriptor)
    temporary = Path(name)
    try:
        write_private_file(temporary, content)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def status() -> None:
    encrypted = encrypted_secret_names()
    LOG.info(f"{ENCRYPTED_SECRETS_FILE}: " + (", ".join(sorted(encrypted)) or "not in use"))
    for filename in ENV_FILES:
        names = plaintext_credentials(common.ROOT / filename)
        if names:
            LOG.warning(f"WARNING: plaintext in {filename}: " + ", ".join(names))
            shadowed = sorted(encrypted & set(names))
            if shadowed:
                LOG.warning(f"WARNING: ignored in {filename}, the encrypted value is used: " + ", ".join(shadowed))
        else:
            LOG.info(f"PASS: no plaintext credential in {filename}")


def encrypt(arguments: Sequence[str]) -> None:
    keys: list[str] = []
    remove = False
    remaining = list(arguments)
    while remaining:
        argument = remaining.pop(0)
        if argument == "--remove-plaintext":
            remove = True
        elif argument in {"--age", "--kms"}:
            if not remaining or not remaining[0] or remaining[0].startswith("-"):
                usage_error(f"{argument} requires a value")
            keys += [argument, remaining.pop(0)]
        else:
            usage_error(f"unsupported secrets encrypt option: {argument}")
    if not keys:
        usage_error("secrets encrypt requires --age or --kms")
    target = common.ROOT / ENCRYPTED_SECRETS_FILE
    if env_file_is_present(target):
        fail(f"{ENCRYPTED_SECRETS_FILE} already exists; change it with `./scripts/maintenance.py secrets edit`")
    if not command_exists("sops"):
        fail("sops is required; see docs/encrypted-secrets.md")
    names = [name for filename in ENV_FILES for name in plaintext_credentials(common.ROOT / filename)]
    # env_or_dotenv expands references the way Compose does, and a value in
    # .env.optional wins over .env, as it does there.
    exported = sorted({name for name in names if os.environ.get(name)})
    if exported:
        fail("unset these exported variables first, they would replace the file values: " + ", ".join(exported))
    values = {name: env_or_dotenv(name, "") for name in dict.fromkeys(names)}
    if not values:
        fail("no credential has a value in .env or .env.optional")
    result = subprocess.run(
        ["sops", "encrypt", "--input-type", "json", "--output-type", "dotenv",
         "--filename-override", ENCRYPTED_SECRETS_FILE, *keys, "/dev/stdin"],
        cwd=common.ROOT, input=json.dumps(values), capture_output=True, check=False, shell=False, text=True,
    )
    if result.returncode:
        fail(f"sops could not encrypt the credentials: {result.stderr.strip()}")
    write_private_file(target, result.stdout)
    try:
        readable = decrypt_secrets(target) == values
    except common.ScriptError:
        target.unlink()
        raise
    if not readable:
        target.unlink()
        fail("the encrypted file did not decrypt to the same values, so it was removed; .env is unchanged")
    LOG.info(f"PASS: encrypted {len(values)} credentials in {ENCRYPTED_SECRETS_FILE} and read them back")
    if not remove:
        LOG.info("The env files still hold the plaintext; empty those values once the stack runs from the encrypted file")
        return
    for filename in ENV_FILES:
        path = common.ROOT / filename
        found = set(plaintext_credentials(path))
        if found:
            replace_private_file(path, without_values(path.read_text(encoding="utf-8"), found))
            LOG.info(f"PASS: emptied {len(found)} credentials in {filename}")
    LOG.info("NEXT: back up the decryption key; delete old copies of the env files, such as .env.bak-*")


def edit() -> None:
    path = common.ROOT / ENCRYPTED_SECRETS_FILE
    if not env_file_is_present(path):
        fail(f"{ENCRYPTED_SECRETS_FILE} does not exist; create it with `secrets encrypt`")
    if not command_exists("sops"):
        fail("sops is required; see docs/encrypted-secrets.md")
    code = subprocess.run(
        ["sops", "edit", "--input-type", "dotenv", "--output-type", "dotenv", str(path)],
        cwd=common.ROOT, check=False, shell=False,
    ).returncode
    # 200: sops found nothing to save.
    if code not in {0, 200}:
        raise SystemExit(code)
    if code == 0:
        LOG.info("NEXT: recreate the services that use the changed values: up ... --force-recreate SERVICE...")


def run_command(arguments: Sequence[str]) -> None:
    if len(arguments) < 2 or arguments[0] != "--":
        usage_error("secrets run requires -- COMMAND [ARGUMENT...]")
    command = list(arguments[1:])
    try:
        os.execvpe(command[0], command, {**common.encrypted_secrets(), **os.environ})
    except OSError as error:
        fail(f"could not start {command[0]}: {error.strerror}")


def main() -> None:
    action, *arguments = sys.argv[1:] or ["help"]
    if action in {"help", "-h", "--help"}:
        print(USAGE, end="")
    elif action == "encrypt":
        encrypt(arguments)
    elif action == "run":
        run_command(arguments)
    elif action not in {"status", "edit"}:
        usage_error(f"unknown secrets command: {action}")
    elif arguments:
        usage_error(f"secrets {action} accepts no additional arguments")
    elif action == "status":
        status()
    else:
        edit()


if __name__ == "__main__":
    run_main(main)
