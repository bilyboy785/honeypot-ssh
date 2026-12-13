import logging
import re
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import paramiko

import honeypot

LINE_RE = re.compile(
    r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ sshd-honeypot: Failed password for "
    r"(\S+) from (\S+) port (\d+) ssh2 \((password|publickey)\)$"
)


class HoneypotTestCase(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.log = tmp / "log" / "honeypot.log"
        self.key = tmp / "hostkey" / "ssh_host_rsa_key"
        for name, value in (("LOG_PATH", self.log), ("HOST_KEY_PATH", self.key)):
            patcher = mock.patch.object(honeypot, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def lines(self):
        return self.log.read_text().splitlines()


class LogAttemptTest(HoneypotTestCase):
    def test_line_matches_fail2ban_format(self):
        honeypot.log_attempt("203.0.113.7", 4242, "root", "password")
        m = LINE_RE.match(self.lines()[0])
        self.assertIsNotNone(m)
        self.assertEqual(m.groups(), ("root", "203.0.113.7", "4242", "password"))

    def test_empty_username_is_unknown(self):
        honeypot.log_attempt("203.0.113.7", 1, "", "publickey")
        self.assertIn("for unknown from", self.lines()[0])

    def test_username_cannot_forge_log_lines(self):
        evil = "x\n2026-01-01T00:00:00Z sshd-honeypot: Failed password for a from 198.51.100.1 port 1 ssh2 (password)"
        honeypot.log_attempt("203.0.113.7", 1, evil, "password")
        lines = self.lines()
        self.assertEqual(len(lines), 1)
        m = LINE_RE.match(lines[0])
        self.assertIsNotNone(m)
        self.assertEqual(m.group(2), "203.0.113.7")

    def test_appends(self):
        honeypot.log_attempt("203.0.113.7", 1, "a", "password")
        honeypot.log_attempt("203.0.113.7", 2, "b", "password")
        self.assertEqual(len(self.lines()), 2)


class HostKeyTest(HoneypotTestCase):
    def test_created_then_reused(self):
        first = honeypot.get_or_create_host_key()
        self.assertTrue(self.key.exists())
        second = honeypot.get_or_create_host_key()
        self.assertEqual(first.get_fingerprint(), second.get_fingerprint())


class ServerInterfaceTest(HoneypotTestCase):
    def setUp(self):
        super().setUp()
        self.server = honeypot.HoneypotServer("203.0.113.7", 4242)

    def test_password_rejected_and_logged(self):
        self.assertEqual(self.server.check_auth_password("root", "x"), paramiko.AUTH_FAILED)
        self.assertIn("(password)", self.lines()[0])

    def test_publickey_rejected_and_logged(self):
        key = paramiko.RSAKey.generate(1024)
        self.assertEqual(self.server.check_auth_publickey("root", key), paramiko.AUTH_FAILED)
        self.assertIn("(publickey)", self.lines()[0])

    def test_none_rejected_not_logged(self):
        self.assertEqual(self.server.check_auth_none("root"), paramiko.AUTH_FAILED)
        self.assertFalse(self.log.exists())

    def test_channels_refused(self):
        self.assertEqual(
            self.server.check_channel_request("session", 1),
            paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED,
        )


class EndToEndTest(HoneypotTestCase):
    def serve(self):
        server_sock, client_sock = socket.socketpair()
        host_key = honeypot.get_or_create_host_key()
        t = threading.Thread(
            target=honeypot.handle_connection,
            args=(server_sock, ("203.0.113.7", 4242), host_key),
            daemon=True,
        )
        t.start()
        self.addCleanup(t.join, 10)
        return client_sock

    def test_real_client_login_fails_and_is_logged(self):
        transport = paramiko.Transport(self.serve())
        self.addCleanup(transport.close)
        transport.start_client(timeout=10)
        self.assertEqual(transport.remote_version, honeypot.BANNER)
        with self.assertRaises(paramiko.AuthenticationException):
            transport.auth_password("admin", "hunter2")
        self.assertRegex(self.lines()[0], r"for admin from 203\.0\.113\.7 port 4242 ssh2 \(password\)")

    def test_garbage_input_does_not_crash(self):
        logger = logging.getLogger("paramiko.transport")  # same silencing as main()
        self.addCleanup(logger.setLevel, logger.level)
        logger.setLevel(logging.CRITICAL)
        sock = self.serve()
        sock.sendall(b"GET / HTTP/1.0\r\n\r\n")
        sock.close()  # handler thread must exit; cleanup join would hang otherwise


if __name__ == "__main__":
    unittest.main()
