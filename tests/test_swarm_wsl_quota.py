import copy
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL))
import wsl_quota
sys.path.pop(0)

HOST = dict(accountId=None, runtime="host", wslDistro=None)
DESKTOP = dict(
    claude=dict(activeAccountId=None, systemDefaultEmail="Me@example.com", systemDefaultOrganizationUuid="org"),
    codex=dict(activeAccountId=None, systemDefault=dict(email="me@example.com", providerAccountId="acct")),
    rateLimits=dict(
        claude=dict(provider="claude", usageMetadata=dict(readingAccount=dict(HOST))),
        codex=dict(provider="codex", usageMetadata=dict(readingAccount=dict(HOST))),
        antigravity=dict(provider="antigravity", usageMetadata=dict(
            account=dict(id="g", email="me@example.com"), readingAccount=dict(HOST, accountId="g")))))
HERE = dict(claude=("me@example.com", "org"), codex=("me@example.com", "acct"), antigravity=("me@example.com",))
ALL = ["codex", "claude", "antigravity"]


class Bridge(unittest.TestCase):
    def read(self, desktop=DESKTOP, here=HERE, agents=ALL, distro="Ubuntu"):
        source = Mock(side_effect=desktop) if isinstance(desktop, Exception) else Mock(return_value=desktop)
        def reader(value):
            return Mock(side_effect=value) if isinstance(value, Exception) else Mock(return_value=value)
        with (patch.dict(os.environ, WSL_DISTRO_NAME=distro), patch.object(wsl_quota, "desktop_accounts", source),
              patch.object(wsl_quota, "IDENTITIES", {a: reader(v) for a, v in here.items()})):
            result = wsl_quota.limits(agents)
        self.source = source
        return result

    def test_same_accounts_are_used(self):
        self.assertEqual(self.read(), DESKTOP["rateLimits"])

    def test_different_or_unknown_account_is_omitted(self):
        for agent in ALL:
            for value in (("other@example.com",) + HERE[agent][1:], None, (), ("",) * len(HERE[agent]),
                          ValueError("x"), subprocess.TimeoutExpired("x", 1)):
                with self.subTest(agent=agent, value=value):
                    self.assertEqual(set(self.read(here=dict(HERE, **{agent: value}))), set(ALL) - {agent})
        for agent in ("claude", "codex"):  # Same address, another organisation.
            changed = dict(HERE, **{agent: ("me@example.com", "other")})
            self.assertNotIn(agent, self.read(here=changed))

    def test_managed_or_foreign_reading_is_omitted(self):
        for agent in ALL:
            for change in (dict(accountId="managed"), dict(runtime="wsl")):
                data = copy.deepcopy(DESKTOP)
                data["rateLimits"][agent]["usageMetadata"]["readingAccount"].update(change)
                with self.subTest(agent=agent, change=change):
                    self.assertEqual(set(self.read(data)), set(ALL) - {agent})
        for agent in ("claude", "codex"):
            data = copy.deepcopy(DESKTOP)
            data[agent]["activeAccountId"] = "managed"
            self.assertNotIn(agent, self.read(data))

    def test_missing_desktop_data_fails_closed(self):
        self.assertEqual(self.read(OSError("no interop")), {})
        self.assertEqual(self.read({}), {})
        self.assertEqual(self.read(dict(DESKTOP, rateLimits=None)), {})

    def test_only_on_wsl_and_only_known_agents(self):
        self.assertEqual(self.read(distro=""), {})
        self.source.assert_not_called()
        self.assertEqual(self.read(agents=["other"]), {})
        self.source.assert_not_called()


class AntigravityIdentity(unittest.TestCase):
    def identity(self, value):
        reply = Mock(side_effect=value) if isinstance(value, Exception) else Mock(return_value=value)
        refuse = Mock(side_effect=AssertionError("no file may be opened"))
        with patch.object(wsl_quota, "output", reply), patch("builtins.open", refuse), \
                patch.object(Path, "read_text", refuse), patch.object(Path, "read_bytes", refuse):
            result = wsl_quota.attempt(wsl_quota.antigravity_identity)
        reply.assert_called_once_with("agy", "login", "--status")
        return result

    def test_address_comes_from_login_status_only(self):
        self.assertEqual(self.identity("Signed in as me@example.com (Google OAuth).\n"), ("me@example.com",))

    def test_signed_out_or_unknown_status_fails_closed(self):
        for value in (subprocess.CalledProcessError(1, "agy"), subprocess.TimeoutExpired("agy", 1), OSError("x"),
                      "", "Not signed in.\n", "Signed in as me@example.com (API key).\n",
                      "Signed in as me@example.com (Google OAuth).\nSigned in as other@example.com (Google OAuth).\n"):
            with self.subTest(value=value):
                self.assertIsNone(self.identity(value))

    def test_unconfirmed_antigravity_is_omitted(self):
        with patch.dict(os.environ, WSL_DISTRO_NAME="Ubuntu"), \
                patch.object(wsl_quota, "desktop_accounts", Mock(return_value=DESKTOP)), \
                patch.object(wsl_quota, "output", Mock(side_effect=subprocess.CalledProcessError(1, "agy"))):
            self.assertEqual(wsl_quota.limits(["antigravity"]), {})


if __name__ == "__main__":
    unittest.main()
