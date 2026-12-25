"""Offline recovery safeguards. No Docker or Kubernetes calls."""

import json
import sys
import time
import unittest
from base64 import b64encode
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.x509.oid import NameOID

from scripts.k8s.metrics import validate_serving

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


class SelectiveRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.node = "devops-lab-v2-worker"
        self.identity = dict(
            node=self.node,
            uid="node-uid",
            ip="172.18.0.2",
            client="a" * 64,
            container="b" * 64,
            invocation="c" * 32,
            server="d" * 64,
        )
        self.base = dict(identity=self.identity, start=time.time() - 20, seen={"csr-old": "old"})
        self.obj = dict(
            metadata=dict(
                name="csr-new",
                uid="new",
                resourceVersion="11",
                creationTimestamp=datetime.now(UTC).isoformat(),
            ),
            spec=dict(
                username="system:node:" + self.node,
                groups=["system:nodes", "system:authenticated"],
                signerName="kubernetes.io/kubelet-serving",
                usages=["digital signature", "server auth"],
                extra={
                    "authentication.kubernetes.io/credential-id": [
                        "X509SHA256=" + self.identity["client"]
                    ]
                },
                request=self.request(),
            ),
        )
        self.file = Path(self.enterContext(TemporaryDirectory())) / "snapshot.json"
        self.file.write_text(json.dumps(self.base))
        self.argv = [
            "recover",
            "--node",
            self.node,
            "--baseline",
            str(self.file),
            "--csr",
            "csr-new",
        ]
        self.enterContext(patch.object(sys, "argv", self.argv))
        self.enterContext(patch.object(recover, "identity", return_value=self.identity))
        self.get = self.enterContext(
            patch.object(recover.check, "get", return_value={"items": [self.obj]})
        )
        self.command = self.enterContext(patch.object(recover.subprocess, "check_output"))
        self.enterContext(patch.dict("os.environ", LAB_CLUSTER="devops-lab-v2"))

    def request(self, ip="172.18.0.2", dns=None, cn=None, invalid=False):
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name(
            [
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "system:nodes"),
                x509.NameAttribute(NameOID.COMMON_NAME, "system:node:" + (cn or self.node)),
            ]
        )
        san = x509.SubjectAlternativeName(
            [x509.DNSName(dns or self.node), x509.IPAddress(ip_address(ip))]
        )
        csr = (
            x509.CertificateSigningRequestBuilder()
            .subject_name(subject)
            .add_extension(san, False)
            .sign(key, hashes.SHA256())
        )
        if invalid:
            der = csr.public_bytes(Encoding.DER)
            csr = x509.load_der_x509_csr(der[:-1] + bytes([der[-1] ^ 1]))
        return b64encode(csr.public_bytes(Encoding.PEM)).decode()

    def confirm(self):
        _, digest = recover.review_one(
            self.base, self.identity, [self.obj], "csr-new", validate_serving
        )
        self.argv.extend(["--approve-reviewed", digest])

    def test_diagnostic(self):
        recover.main()
        self.command.assert_not_called()

    def test_one_write_among_unrelated_and_stale(self):
        self.confirm()
        old = deepcopy(self.obj)
        old["metadata"].update(name="csr-old", uid="old")
        old["spec"]["request"] = self.request(ip="172.18.0.4")
        other = deepcopy(self.obj)
        other["metadata"].update(name="csr-other", uid="other")
        other["spec"]["username"] = "system:node:other"
        self.get.return_value = {"items": [other, old, self.obj]}
        recover.main()
        self.command.assert_called_once()
        cmd = self.command.call_args.args[0]
        self.assertEqual(
            cmd[:5], ["kubectl", "--context", "kind-devops-lab-v2", "replace", "--raw"]
        )
        self.assertTrue(cmd[5].endswith("/csr-new/approval"))
        body = json.loads(self.command.call_args.kwargs["input"])
        self.assertEqual(body["metadata"], self.obj["metadata"])
        self.assertEqual(body["status"]["conditions"][0]["type"], "Approved")

    def test_bad_profile(self):
        for update in (
            dict(request=self.request(ip="172.18.0.4")),
            dict(request=self.request(dns="other")),
            dict(request=self.request(cn="other")),
            dict(request=self.request(invalid=True)),
            dict(username="system:node:other"),
            dict(signerName="other"),
            dict(groups=[]),
            dict(usages=["server auth", "client auth"]),
            dict(extra={}),
            dict(extra={"authentication.kubernetes.io/credential-id": ["X509SHA256=wrong"]}),
        ):
            with (
                self.subTest(field=list(update)),
                patch.dict(self.obj["spec"], update),
                self.assertRaises(RuntimeError),
            ):
                recover.main()
        self.command.assert_not_called()

    def test_ambiguous(self):
        self.confirm()
        second = deepcopy(self.obj)
        second["metadata"].update(name="csr-second", uid="second")
        self.get.return_value = {"items": [self.obj, second]}
        with self.assertRaisesRegex(RuntimeError, "exactly one"):
            recover.main()
        self.command.assert_not_called()

    def test_race(self):
        self.confirm()
        for field in ("uid", "resourceVersion"):
            changed = deepcopy(self.obj)
            changed["metadata"][field] = "replacement"
            self.get.side_effect = [{"items": [self.obj]}, {"items": [changed]}]
            with self.subTest(field=field), self.assertRaisesRegex(RuntimeError, "changed before"):
                recover.main()
        self.command.assert_not_called()

    def test_window_and_identity(self):
        for update in (
            dict(start=time.time() - 181),
            dict(start=time.time() + 10),
            dict(seen={"csr-new": "new"}),
            dict(identity=dict(self.identity, uid="other")),
            dict(identity=dict(self.identity, invocation="other")),
        ):
            self.file.write_text(json.dumps(dict(self.base, **update)))
            with self.subTest(field=list(update)), self.assertRaises(RuntimeError):
                recover.main()
        self.command.assert_not_called()

    def test_no_retry_or_mixed_modes(self):
        self.confirm()
        self.command.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            recover.main()
        self.argv.extend(["--approve-serving", "csr-new"])
        with self.assertRaises(SystemExit):
            recover.main()
        self.command.assert_called_once()

    def test_snapshot_no_cluster_write_or_overwrite(self):
        path = self.file.with_name("new.json")
        self.argv[:] = ["recover", "--node", self.node, "--snapshot", str(path)]
        recover.main()
        self.assertEqual(json.loads(path.read_text())["seen"], {"csr-new": "new"})
        with self.assertRaises(FileExistsError):
            recover.main()
        self.command.assert_not_called()

    def test_review_changed(self):
        self.confirm()
        self.obj["metadata"]["resourceVersion"] = "12"
        with self.assertRaisesRegex(RuntimeError, "Review changed"):
            recover.main()
        self.command.assert_not_called()

    def test_non_pending(self):
        self.obj["status"] = {"conditions": [{"type": "Denied"}]}
        with self.assertRaisesRegex(RuntimeError, "not Pending"):
            recover.main()
        self.command.assert_not_called()

    def test_duplicate_selector(self):
        self.confirm()
        self.argv.extend(["--csr", "csr-new"])
        with self.assertRaises(SystemExit):
            recover.main()
        self.command.assert_not_called()

    def test_node_checks(self):
        node = dict(
            metadata=dict(name=self.node),
            status=dict(
                addresses=[dict(type="InternalIP", address=self.identity["ip"])],
                conditions=[dict(type="Ready", status="True")],
            ),
        )
        self.get.return_value = {"items": [node]}
        self.assertEqual(recover.ready_nodes({self.node: self.identity["ip"]}), [node])
        with self.assertRaisesRegex(RuntimeError, "InternalIP mismatch"):
            recover.ready_nodes({self.node: "172.18.0.4"})
        node["status"]["conditions"][0]["status"] = "False"
        with self.assertRaisesRegex(RuntimeError, "Not Ready"):
            recover.ready_nodes({self.node: self.identity["ip"]})
        self.command.assert_not_called()


class IdentityTests(unittest.TestCase):
    def test_public_certificates(self):
        node = "devops-lab-v2-worker"
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "system:node:" + node)])

        def certificate(ip):
            now = datetime.now(UTC)
            san = x509.SubjectAlternativeName([x509.DNSName(node), x509.IPAddress(ip_address(ip))])
            return (
                x509.CertificateBuilder()
                .issuer_name(subject)
                .subject_name(subject)
                .serial_number(x509.random_serial_number())
                .public_key(key.public_key())
                .not_valid_before(now - timedelta(minutes=1))
                .not_valid_after(now + timedelta(hours=1))
                .add_extension(san, False)
                .sign(key, hashes.SHA256())
            )

        client = certificate("172.18.0.2")
        ips = {name: f"172.18.0.{i}" for i, name in enumerate(sorted(recover.NODES), 1)}
        with (
            patch.object(recover, "preflight", return_value=ips),
            patch.object(
                recover, "ready_nodes", return_value=[dict(metadata=dict(name=node, uid="uid-1"))]
            ),
            patch.object(recover, "docker") as docker,
        ):

            def responses(ip):
                return [
                    "b" * 64,
                    "c" * 32,
                    "active",
                    client.public_bytes(Encoding.PEM).decode(),
                    certificate(ip).public_bytes(Encoding.PEM).decode(),
                ]

            docker.side_effect = responses("172.18.0.4")
            result = recover.identity(node)
            self.assertEqual(result["client"], client.fingerprint(hashes.SHA256()).hex())
            self.assertEqual(result["uid"], "uid-1")
            self.assertEqual(result["ip"], "172.18.0.2")
            docker.side_effect = responses("172.18.0.2")
            with self.assertRaisesRegex(RuntimeError, "stale serving SAN"):
                recover.identity(node)
