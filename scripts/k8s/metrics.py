"""Bootstrap TLS for Metrics Server in the dedicated kind lab."""

import base64
import hashlib
import ipaddress
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml
from cryptography import x509
from cryptography.x509.oid import NameOID

CLUSTER = os.environ.get("LAB_CLUSTER", "devops-lab-v2")
if CLUSTER not in {"devops-lab-v2", "devops-lab-v2-acceptance"}:
    raise SystemExit("Unsupported lab cluster")


def kubectl(*args, data=None):
    return subprocess.check_output(
        ["kubectl", "--context", "kind-" + CLUSTER, *args], input=data, timeout=40
    )


def approve_serving(reviewed=None, docker_ips=None):
    nodes = json.loads(kubectl("get", "nodes", "-o", "json"))["items"]
    expected = {CLUSTER + suffix for suffix in ("-control-plane", "-worker", "-worker2")}
    if {n["metadata"]["name"] for n in nodes} != expected:
        raise RuntimeError("Unexpected node set")
    addresses = {
        n["metadata"]["name"]: {
            ipaddress.ip_address(a["address"])
            for a in n["status"]["addresses"]
            if a["type"] == "InternalIP"
        }
        for n in nodes
    }
    if docker_ips is not None and addresses != {
        node: {ipaddress.ip_address(ip)} for node, ip in docker_ips.items()
    }:
        raise RuntimeError("Node IP changed")
    batch = []
    for obj in json.loads(kubectl("get", "csr", "-o", "json"))["items"]:
        spec = obj["spec"]
        if (
            obj.get("status", {}).get("conditions")
            or obj.get("status", {}).get("certificate")
            or spec["signerName"] != "kubernetes.io/kubelet-serving"
        ):
            continue
        csr = x509.load_pem_x509_csr(base64.b64decode(spec["request"]))
        name = spec["username"].removeprefix("system:node:")
        sans = csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        if not (
            csr.is_signature_valid
            and name in expected
            and spec["username"] == "system:node:" + name
            and "system:nodes" in spec["groups"]
            and csr.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
            == [x509.NameAttribute(NameOID.COMMON_NAME, spec["username"])]
            and csr.subject.get_attributes_for_oid(NameOID.ORGANIZATION_NAME)
            == [x509.NameAttribute(NameOID.ORGANIZATION_NAME, "system:nodes")]
            and set(sans.get_values_for_type(x509.IPAddress)) == addresses[name]
            and all(
                isinstance(a, x509.IPAddress) or (isinstance(a, x509.DNSName) and a.value == name)
                for a in sans
            )
            and "server auth" in spec["usages"]
            and set(spec["usages"]) <= {"server auth", "key encipherment", "digital signature"}
        ):
            raise RuntimeError("Unexpected serving CSR for " + name)
        batch.append(obj)
    if (
        reviewed is not None
        and {o["metadata"]["name"]: o["metadata"]["uid"] for o in batch} != reviewed
    ):
        raise SystemExit("Pending CSR set changed. Review again.")
    for obj in batch:
        name = obj["metadata"]["name"]
        if reviewed is None:
            kubectl("certificate", "approve", name)
        else:
            # PUT preserves the validated UID and resourceVersion on conflicts.
            obj["status"] = {
                "conditions": [
                    {
                        "type": "Approved",
                        "status": "True",
                        "reason": "LabReview",
                        "message": "Reviewed kind serving CSR",
                    }
                ]
            }
            path = "/apis/certificates.k8s.io/v1/certificatesigningrequests/"
            kubectl(
                "replace",
                "--raw",
                path + name + "/approval",
                "-f",
                "-",
                data=json.dumps(obj).encode(),
            )
        print("Approved", name)


def install(docs):
    # The serving key stays outside Git. The API aggregator trusts this lab CA.
    with tempfile.TemporaryDirectory() as folder:

        def ssl(*args):
            subprocess.run(
                ["openssl", *args],
                cwd=folder,
                check=True,
                timeout=15,
                stderr=subprocess.PIPE,
            )

        ssl(
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "366",
            "-subj",
            "/CN=lab-metrics-ca",
            "-addext",
            "basicConstraints=critical,CA:TRUE",
            "-keyout",
            "ca.key",
            "-out",
            "ca.crt",
        )
        ssl(
            "req",
            "-new",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            "tls.key",
            "-subj",
            "/CN=metrics-server.kube-system.svc",
            "-out",
            "req",
        )
        Path(folder, "ext").write_text(
            "subjectAltName=DNS:metrics-server.kube-system.svc\nextendedKeyUsage=serverAuth\n"
        )
        ssl(
            "x509",
            "-req",
            "-in",
            "req",
            "-CA",
            "ca.crt",
            "-CAkey",
            "ca.key",
            "-CAcreateserial",
            "-days",
            "365",
            "-extfile",
            "ext",
            "-out",
            "tls.crt",
        )
        kubectl(
            "-n",
            "kube-system",
            "create",
            "secret",
            "tls",
            "metrics-serving",
            "--cert=" + folder + "/tls.crt",
            "--key=" + folder + "/tls.key",
        )
        ca = base64.b64encode(Path(folder, "ca.crt").read_bytes()).decode()
    for doc in docs:
        if doc["kind"] == "APIService":
            doc["spec"].pop("insecureSkipTLSVerify", None)
            doc["spec"]["caBundle"] = ca
        if doc["kind"] == "Deployment":
            pod = doc["spec"]["template"]["spec"]
            pod["volumes"].append({"name": "tls", "secret": {"secretName": "metrics-serving"}})
            container = pod["containers"][0]
            container["volumeMounts"].append({"name": "tls", "mountPath": "/tls", "readOnly": True})
            container["args"].extend(
                [
                    "--tls-cert-file=/tls/tls.crt",
                    "--tls-private-key-file=/tls/tls.key",
                    "--kubelet-certificate-authority=/var/run/secrets/kubernetes.io/serviceaccount/ca.crt",
                ]
            )
    print(kubectl("apply", "-f", "-", data=yaml.safe_dump_all(docs).encode()).decode())


if __name__ == "__main__":
    if len(sys.argv) > 2 or not os.environ.get("KUBECONFIG") or ":" in os.environ["KUBECONFIG"]:
        raise SystemExit("Specify a dedicated KUBECONFIG")
    if len(sys.argv) == 2:
        if not Path(sys.argv[1]).is_file():
            raise SystemExit("Missing Metrics Server manifest")
        manifest = Path(sys.argv[1]).read_bytes()
        expected = next(
            line.split()[0]
            for line in Path(__file__).with_name("checksums").read_text().splitlines()
            if line.endswith("  ms.yaml")
        )
        if hashlib.sha256(manifest).hexdigest() != expected:
            raise SystemExit("Unexpected Metrics Server manifest")
        docs = list(yaml.safe_load_all(manifest))
        if kubectl(
            "-n",
            "kube-system",
            "get",
            "secret",
            "metrics-serving",
            "--ignore-not-found",
            "-oname",
        ):
            raise SystemExit("Metrics serving secret already exists. Refusing to replace it.")
    approve_serving()
    if len(sys.argv) == 2:
        install(docs)
