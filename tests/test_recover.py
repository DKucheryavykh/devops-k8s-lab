"""Offline recovery safeguards. No Docker or Kubernetes calls."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

with patch.object(
    sys, "path", [str(Path(__file__).resolve().parents[1] / "monitoring/scripts"), *sys.path]
):
    import recover


class RecoveryTests(unittest.TestCase):
    def test_pending(self):
        csr = {
            "metadata": {"name": "csr-a", "uid": "uid-a"},
            "spec": {
                "signerName": "kubernetes.io/kubelet-serving",
                "username": "system:node:test",
                "usages": ["server auth"],
            },
        }
        with (
            patch.object(recover.check, "get", side_effect=[{"items": []}, {"items": [csr]}] * 2),
            patch.object(recover.runpy, "run_path") as validator,
        ):
            for names in (None, ["csr-b"]):
                with self.assertRaises(SystemExit):
                    recover.certificates({}, names)
            validator.assert_not_called()

    def test_transient(self):
        with (
            patch.object(sys, "argv", ["recover", "--wait", "10", "--approve-serving", "csr-a"]),
            patch.object(recover, "preflight", side_effect=[TimeoutError(), {}, {}]),
            patch.object(recover, "certificates") as cert,
            patch.object(recover, "health", side_effect=[ConnectionResetError(), None]),
            patch.object(recover.time, "sleep") as sleep,
        ):
            recover.main()
            self.assertEqual([c.args[1] for c in cert.call_args_list], [["csr-a"], None])
            self.assertTrue(all(c.args[0] <= 10 for c in sleep.call_args_list))

    def test_deadline(self):
        with (
            patch.object(sys, "argv", ["recover", "--wait", "1"]),
            patch.object(recover, "preflight", side_effect=TimeoutError()),
            patch.object(recover.time, "monotonic", side_effect=[0, 0, 0, 1]),
            patch.object(recover.time, "sleep") as sleep,
        ):
            with self.assertRaises(TimeoutError):
                recover.main()
            sleep.assert_called_once_with(1)
