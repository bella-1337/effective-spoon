# Encrypted secrets

<span class="profile profile-prod">prod</span> <span class="profile profile-dev">dev</span>

[← Back to the README](../README.md#documentation). Run all commands from the repository root.

`.env` and `.env.optional` can hold the stack's credentials in plaintext, or
[SOPS](https://getsops.io/docs/) can keep them encrypted in `secrets.enc.env`.
This is optional: without that file, nothing changes.

`./scripts/maintenance.py` decrypts the file in memory for each Compose command
it runs. An exported variable wins over the encrypted value, which wins over
`.env.optional` and `.env`. Ordinary settings stay in the env files.

Encryption protects the credentials on the host's disk and in copies of the
folder. It does not protect them from anyone who can use the decryption key, or
from anyone with access to Docker on this host. Containers receive the
credentials as [files](environment-variables.md#secret-files), so
`docker inspect` does not show them.

## Set it up

1. On the Linux host, install SOPS from its
   [release page](https://github.com/getsops/sops/releases/tag/v3.13.3), and
   check the download before installing it. For x86-64:

    ```sh
    cd "$(mktemp -d)"
    base=https://github.com/getsops/sops/releases/download/v3.13.3
    curl --fail --location --remote-name "$base/sops-v3.13.3.linux.amd64"
    curl --fail --location --remote-name "$base/sops-v3.13.3.checksums.txt"
    sha256sum --check --ignore-missing sops-v3.13.3.checksums.txt &&
      sudo install -m 0755 sops-v3.13.3.linux.amd64 /usr/local/bin/sops
    cd -
    ```

    The release page also shows how to verify the checksum file's signature with
    `cosign`. For another architecture, use that release's matching file.

    For a local key, also install `age`: `sudo apt install age` on Debian 12 or
    Ubuntu 22.04 and newer, or `sudo dnf install age` on Fedora.

2. Choose the key that decrypts the file:
    - **A cloud key service** (AWS KMS) suits production: access is logged and
      can be withdrawn. The host needs permission to use the key.
    - **An age key** suits a single host. Create it as the account that runs the
      stack. SOPS finds it at this path without further settings:

    ```sh
    install -d -m 0700 ~/.config/sops/age
    age-keygen -o ~/.config/sops/age/keys.txt
    chmod 600 ~/.config/sops/age/keys.txt
    ```

3. Back up the key somewhere other than this host. Without it, the credentials
   cannot be recovered.
4. Encrypt the credentials, start the stack, and check it:

    ```sh
    ./scripts/maintenance.py secrets encrypt --age "$(age-keygen -y ~/.config/sops/age/keys.txt)"
    ./scripts/maintenance.py secrets status
    ./scripts/maintenance.py up --profile prod -d --wait
    ```

    For AWS KMS, use `--kms <key ARN>` instead. Repeat `--age` or `--kms` to let
    several keys decrypt the file.

5. Empty the credentials in `.env` and `.env.optional`, but keep their lines
   (`PG_PASSWORD=`). `secrets status` lists what is still in plaintext. Passing
   `--remove-plaintext` in step 4 does this for you after the encrypted file has
   been read back.
6. Delete old copies of the env files, such as `.env.bak-*`, and rotate any
   credential that others could have read.

## Everyday use

| Task | Command |
| --- | --- |
| List encrypted and plaintext credentials, by name | `./scripts/maintenance.py secrets status` |
| Change or add a credential | `./scripts/maintenance.py secrets edit` |
| Apply a change | `./scripts/maintenance.py up --profile prod -d --force-recreate <services>` |
| Run Compose directly | `./scripts/maintenance.py secrets run -- docker compose ps` |

Some guides read the master key from `.env` with `grep`. With encrypted secrets,
use this instead:

```sh
LITELLM_MASTER_KEY="$(./scripts/maintenance.py secrets run -- printenv LITELLM_MASTER_KEY)"
```

Older releases kept a plaintext copy of the master key for Prometheus in
`litellm/secrets/litellm-master-key`. This release does not read it. Delete it,
unless you may roll back to such a release.

A plain `docker compose` command does not decrypt the file. It stops with a
message such as `Set PG_PASSWORD in .env`; run it through `secrets run`.

`lens secrets` writes the values it generates to the env files. Move them with
`secrets edit`.

## Accounts and scheduled jobs

- **Use one account.** SOPS looks for the age key in the home folder of the
  account that runs the command. Under `sudo` or from another account, set
  `SOPS_AGE_KEY_FILE` to the key's full path.
- **Cron.** Cron does not read shell profiles. Set `PATH` in the crontab so it
  includes `/usr/local/bin`, as in
  [Run it daily with cron](backup-and-restore.md#run-it-daily-with-cron).
- **After a reboot.** Docker restarts the existing containers without the key.
  The key is needed again only to create or recreate containers.

## Protect the file

`secrets.enc.env` is ignored by Git and has mode `0600`. The names of the
credentials stay readable in it; the values do not. The database backup does not
include it, so back it up separately from its key.
