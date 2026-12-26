from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import maintenance_common as common  # noqa: E402
import stack_contracts.compose as compose_contracts  # noqa: E402
import stack_yaml  # noqa: E402
from commands import stack_secrets  # noqa: E402

ENCRYPTED = "PG_PASSWORD=ENC[data]\nQDRANT_API_KEY=ENC[data]\nsops_version=3.13.3\n"


class StackSecretsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(common, "ROOT", self.root))
        common._encrypted_secrets.cache_clear()
        self.addCleanup(common._encrypted_secrets.cache_clear)

    def write(self, name: str, content: str) -> Path:
        path = self.root / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_credentials_are_recognised_by_name(self) -> None:
        for name in ("PG_PASSWORD", "LITELLM_MASTER_KEY", "BEDROCK_ACCESS_KEY_ID", "LITELLM_LICENSE",
                     "WEATHER_AGENT_LITELLM_KEY", "GRAFANA_SECURITY_SECRET_KEY", "LENS_ADMIN_TOKEN"):
            self.assertTrue(stack_secrets.is_credential(name), name)
        for name in ("BGE_M3_MAX_BATCH_TOKENS", "PROVIDER_SECRETS_DIR", "EMAIL_SUBJECT_KEY_CREATED",
                     "TRAEFIK_TLS_KEY_FILE", "CLAUDE_ROUTER_SIMPLE_KEYWORDS", "PG_USER"):
            self.assertFalse(stack_secrets.is_credential(name), name)

    def test_every_credential_compose_reads_is_recognised(self) -> None:
        root = SCRIPTS.parent
        source = "".join(path.read_text(encoding="utf-8") for path in root.glob("*compose*.yml"))
        names = {match[1] for match in compose_contracts.re.finditer(r"(?:\$\{|environment: )([A-Z0-9_]+)", source)}
        suspicious = {
            name for name in names
            if compose_contracts.re.search(r"PASSWORD|SECRET|_KEY$|_KEY_ID$|TOKEN$|LICENSE", name)
        }
        self.assertGreater(len(suspicious), 20)
        self.assertEqual(sorted(name for name in suspicious if not stack_secrets.is_credential(name)),
                         ["PROVIDER_SECRETS_DIR"])

    def test_encrypted_values_reach_only_compose_with_this_env_file(self) -> None:
        env = self.write(".env", "PG_PASSWORD=\n")
        self.write("secrets.enc.env", ENCRYPTED)
        with patch.object(common, "decrypt_secrets", return_value={"PG_PASSWORD": "hidden"}) as decrypt:
            self.assertIsNone(common.command_environment(["docker", "ps", str(env)]))
            self.assertIsNone(common.command_environment(
                ["docker", "compose", "--env-file", str(self.root / ".env.example"), "config"]))
            decrypt.assert_not_called()
            environment = common.command_environment(common.compose_command(["config"]))
            assert environment is not None
            self.assertEqual(environment["PG_PASSWORD"], "hidden")
            with patch.dict(os.environ, {"PG_PASSWORD": "exported"}):
                environment = common.command_environment(common.compose_command(["config"]))
                assert environment is not None
                self.assertEqual(environment["PG_PASSWORD"], "exported")

    def test_lookups_decrypt_only_for_encrypted_names(self) -> None:
        self.write(".env", "PG_PASSWORD=plain\nPG_USER=litellm\n")
        self.write("secrets.enc.env", ENCRYPTED)
        self.assertEqual(common.encrypted_secret_names(), {"PG_PASSWORD", "QDRANT_API_KEY"})
        with patch.object(common, "decrypt_secrets", return_value={"PG_PASSWORD": "hidden"}) as decrypt:
            self.assertEqual(common.env_or_dotenv("PG_USER", ""), "litellm")
            decrypt.assert_not_called()
            self.assertEqual(common.env_or_dotenv("PG_PASSWORD", ""), "hidden")

    def test_a_failed_decryption_stops_and_shows_no_output(self) -> None:
        path = self.write("secrets.enc.env", ENCRYPTED)
        failed = subprocess.CompletedProcess([], 128, "PG_PASSWORD=leak", "leak")
        with patch.object(common, "command_exists", return_value=True), patch.object(
            common.subprocess, "run", return_value=failed
        ), self.assertRaisesRegex(common.ScriptError, "could not decrypt") as raised:
            common.decrypt_secrets(path)
        self.assertNotIn("leak", str(raised.exception))

    def test_symlinked_encrypted_file_is_refused(self) -> None:
        self.write("target", ENCRYPTED)
        (self.root / "secrets.enc.env").symlink_to(self.root / "target")
        with self.assertRaisesRegex(common.ScriptError, "unsafe"):
            common.encrypted_secret_names()

    def test_encrypt_refuses_to_replace_the_file(self) -> None:
        self.write(".env", "PG_PASSWORD=plain\n")
        self.write("secrets.enc.env", ENCRYPTED)
        with self.assertRaisesRegex(common.ScriptError, "already exists"):
            stack_secrets.encrypt(["--age", "age1example"])

    def test_a_failed_read_back_keeps_the_plaintext(self) -> None:
        env = self.write(".env", "PG_PASSWORD=plain\n")
        encrypted = subprocess.CompletedProcess([], 0, ENCRYPTED, "")
        with patch.dict(os.environ), patch.object(stack_secrets, "command_exists", return_value=True), patch.object(
            stack_secrets.subprocess, "run", return_value=encrypted
        ), patch.object(stack_secrets, "decrypt_secrets", return_value={}):
            os.environ.pop("PG_PASSWORD", None)
            with self.assertRaisesRegex(common.ScriptError, "did not decrypt to the same values"):
                stack_secrets.encrypt(["--age", "age1example", "--remove-plaintext"])
        self.assertEqual(env.read_text(encoding="utf-8"), "PG_PASSWORD=plain\n")
        self.assertFalse((self.root / "secrets.enc.env").exists())

    @unittest.skipUnless(shutil.which("sops") and shutil.which("age-keygen"), "needs sops and age")
    def test_round_trip_with_sops(self) -> None:
        key = self.root / "key.txt"
        subprocess.run(["age-keygen", "-o", str(key)], check=True, capture_output=True)
        recipient = subprocess.run(["age-keygen", "-y", str(key)], check=True, capture_output=True, text=True)
        env = self.write(".env", "# keep\nPG_USER=litellm\nPG_PASSWORD=p'l\"a in\nQDRANT_API_KEY='a$b'\n")
        optional = self.write(".env.optional", "OPENWEBUI_SECRET_KEY=other # note\n")
        with patch.dict(os.environ, {"SOPS_AGE_KEY_FILE": str(key)}):
            for name in ("PG_PASSWORD", "QDRANT_API_KEY", "OPENWEBUI_SECRET_KEY"):
                os.environ.pop(name, None)
            stack_secrets.encrypt(["--age", recipient.stdout.strip(), "--remove-plaintext"])
            values = common.encrypted_secrets()
        self.assertEqual(values["PG_PASSWORD"], "p'l\"a in")
        self.assertEqual(values["QDRANT_API_KEY"], "a$b")
        self.assertEqual(env.read_text(encoding="utf-8"), "# keep\nPG_USER=litellm\nPG_PASSWORD=\nQDRANT_API_KEY=\n")
        self.assertEqual(optional.read_text(encoding="utf-8"), "OPENWEBUI_SECRET_KEY=\n")
        encrypted = self.root / "secrets.enc.env"
        self.assertNotIn("a$b", encrypted.read_text(encoding="utf-8"))
        self.assertEqual(stat.S_IMODE(encrypted.stat().st_mode), 0o600)


class SecretFileContractTests(unittest.TestCase):
    def test_credentials_in_the_environment_are_reported(self) -> None:
        services: dict[str, object] = {
            "litellm-prod": {"environment": {"DATABASE_URL": "postgresql://litellm@postgres/db"}},
            "grafana": {"environment": {"GF_SECURITY_ADMIN_PASSWORD__FILE": "/run/secrets/GRAFANA_ADMIN_PASSWORD"}},
            "openwebui": {"environment": {"EXTERNAL_DOCUMENT_LOADER_API_KEY": "xberg-api-has-no-authentication"}},
            "weather-agent": {"environment": {"WEATHER_AGENT_SHARED_SECRET": "hidden-value"}},
        }
        self.assertEqual(compose_contracts.secret_environment_failures(services), [])
        services["litellm-prod"] = {"environment": {"DATABASE_URL": "postgresql://litellm:hidden-value@postgres/db"}}
        services["grafana"] = {"environment": {"GF_SECURITY_SECRET_KEY": "hidden-value"}}
        failures = compose_contracts.secret_environment_failures(services)
        self.assertEqual(len(failures), 2)
        self.assertNotIn("hidden-value", json.dumps(failures))

    def test_each_compose_secret_has_a_line_in_an_example(self) -> None:
        # Compose refuses to create a container whose secret variable is unset.
        root = SCRIPTS.parent
        examples = "".join((root / name).read_text(encoding="utf-8") for name in (".env.example", ".env.optional.example"))
        found = 0
        for filename in ("docker-compose.yml", "compose.optional.yml"):
            source = stack_yaml.mapping(stack_yaml.loads((root / filename).read_text(encoding="utf-8")))
            for name in stack_yaml.mapping(source.get("secrets")):
                self.assertRegex(examples, rf"(?m)^{name}=", name)
                found += 1
        self.assertGreater(found, 25)


class UnsetSecretVariableTests(unittest.TestCase):
    CONFIG = {"secrets": {"A_KEY": {"environment": "A_KEY"}, "B_KEY": {"environment": "B_KEY"}}}

    def unset(self, files: dict[str, str]) -> list[str]:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, content in files.items():
                (root / name).write_text(content, encoding="utf-8")
                (root / name).chmod(0o600)
            with patch.object(common, "ROOT", root), patch.dict(os.environ):
                os.environ.pop("A_KEY", None)
                os.environ.pop("B_KEY", None)
                return common.unset_secret_variables(self.CONFIG)

    def test_a_missing_line_is_named_and_an_empty_one_is_accepted(self) -> None:
        self.assertEqual(self.unset({".env": "A_KEY=\n"}), ["B_KEY"])
        self.assertEqual(self.unset({".env": "A_KEY=\nB_KEY=x\n"}), [])

    def test_encrypted_and_unused_optional_variables_are_not_missing(self) -> None:
        self.assertEqual(self.unset({".env": "A_KEY=\n", "secrets.enc.env": "B_KEY=ENC[x]\nsops_version=1\n"}), [])
        optional = {".env": "A_KEY=\n", ".env.optional.example": "B_KEY=\n"}
        self.assertEqual(self.unset(optional), [])
        self.assertEqual(self.unset({**optional, ".env.optional": "OTHER=\n"}), ["B_KEY"])


if __name__ == "__main__":
    unittest.main()
