"""Post-WSL v2 checks. Approval requires an explicit approval flag."""

import argparse
import hashlib
import json
import os
import re
import runpy
import subprocess
import sys
import time
from datetime import datetime
from http.client import HTTPException
from ipaddress import ip_address
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request

import check
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.x509.oid import NameOID

LAB = "devops-lab-v2"
NODES = {LAB + suffix for suffix in ("-control-plane", "-worker", "-worker2")}
ROOT = Path(__file__).resolve().parents[2]


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True, timeout=12).strip()


def preflight():
    cfg = Path(os.getenv("KUBECONFIG") or Path.home() / ".kube/devops-lab-v2.yaml")
    if not cfg.is_file() or cfg.resolve() != (Path.home() / ".kube/devops-lab-v2.yaml").resolve():
        raise SystemExit("Use ~/.kube/devops-lab-v2.yaml")
    os.environ["KUBECONFIG"] = str(cfg.resolve())
    os.environ["LAB_CLUSTER"] = LAB
    fmt = '{{.State.Running}} {{index .Config.Labels "io.x-k8s.kind.cluster"}} {{.NetworkSettings.Networks.kind.IPAddress}}'
    addresses = {}
    for node in sorted(NODES):
        fields = docker("inspect", "-f", fmt, node).split()
        require(len(fields) == 3, "Waiting for IP " + node)
        running, owner, ip = fields
        if owner != LAB:
            raise SystemExit("Unexpected Docker cluster")
        require(running == "true", "Check Docker node " + node)
        addresses[node] = ip
    cp = LAB + "-control-plane"
    server = check.k("config", "view", "--minify", "-ojsonpath={.clusters[0].cluster.server}")
    if server != "https://" + docker("port", cp, "6443/tcp") or not server.startswith(
        "https://127.0.0.1:"
    ):
        raise SystemExit("Unexpected API endpoint")
    require(docker("port", cp, "30080/tcp") == "127.0.0.1:18081", "Unexpected HTTP port")
    limit = int(Path("/proc/sys/fs/inotify/max_user_instances").read_text())
    print("inotify instances limit", limit, flush=True)
    if limit < 512:
        print("Below the tested 512. Check kube-proxy fsnotify errors if startup stalls.")
    return addresses


def ready_nodes(addresses):
    nodes = check.get("nodes")["items"]
    require(
        {n["metadata"]["name"] for n in nodes} == set(addresses) and len(nodes) == len(addresses),
        "Unexpected node set",
    )
    for n in nodes:
        name = n["metadata"]["name"]
        ips = [a["address"] for a in n["status"]["addresses"] if a["type"] == "InternalIP"]
        require(ips == [addresses[name]], "Docker/InternalIP mismatch")
        require(
            any(c["type"] == "Ready" and c["status"] == "True" for c in n["status"]["conditions"]),
            "Not Ready",
        )
        require(not n["metadata"].get("deletionTimestamp"), "Deleting node")
    return nodes


def certificates(addresses, approve):
    ready_nodes(addresses)
    pending = [
        o
        for o in check.get("csr")["items"]
        if o["spec"]["signerName"] == "kubernetes.io/kubelet-serving"
        and not o.get("status", {}).get("conditions")
        and not o.get("status", {}).get("certificate")
    ]
    for o in pending:
        print("Pending", o["metadata"]["name"], o["spec"]["username"])
        require("server auth" in o["spec"]["usages"], "Unexpected usage")
    if pending:
        reviewed = {o["metadata"]["name"]: o["metadata"]["uid"] for o in pending}
        if set(approve or []) != set(reviewed):
            raise SystemExit("Inspect all Pending serving CSRs and specify their names")
        validator = runpy.run_path(str(ROOT / "scripts/k8s/metrics.py"))
        validator["approve_serving"](reviewed, addresses)
    for name, ip in addresses.items():
        result = docker(
            "exec",
            name,
            "openssl",
            "x509",
            "-noout",
            "-checkip",
            ip,
            "-in",
            "/var/lib/kubelet/pki/kubelet-server-current.pem",
        )
        require("does match certificate" in result, "Stale kubelet SAN " + name)


def identity(node):
    addresses = preflight()
    require(
        set(addresses) == NODES and len(set(addresses.values())) == len(NODES),
        "Unexpected Docker addresses",
    )
    nodes = ready_nodes(addresses)
    uid = next(n["metadata"]["uid"] for n in nodes if n["metadata"]["name"] == node)
    container = docker("inspect", "-f", "{{.Id}}", node)
    require(uid and re.fullmatch("[0-9a-f]{64}", container), "Missing identity")
    invocation = docker(
        "exec", container, "systemctl", "show", "-p", "InvocationID", "--value", "kubelet"
    )
    require(
        re.fullmatch("[0-9a-f]{32}", invocation) and int(invocation, 16),
        "Missing kubelet invocation",
    )
    require(
        docker("exec", container, "systemctl", "is-active", "kubelet") == "active",
        "Kubelet inactive",
    )

    # Export only public certificates, never the combined PEM containing a private key.
    def public_cert(role):
        pem = docker(
            "exec",
            container,
            "openssl",
            "x509",
            "-in",
            f"/var/lib/kubelet/pki/kubelet-{role}-current.pem",
        )
        return x509.load_pem_x509_certificate(pem.encode())

    client = public_cert("client")
    server = public_cert("server")
    require(
        client.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        == [x509.NameAttribute(NameOID.COMMON_NAME, "system:node:" + node)],
        "Unexpected kubelet client",
    )
    san = server.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    require(
        san.get_values_for_type(x509.DNSName) == [node]
        and ip_address(addresses[node]) not in san.get_values_for_type(x509.IPAddress),
        "Expected stale serving SAN",
    )
    return dict(
        node=node,
        uid=uid,
        ip=addresses[node],
        container=container,
        invocation=invocation,
        client=client.fingerprint(hashes.SHA256()).hex(),
        server=server.fingerprint(hashes.SHA256()).hex(),
    )


def review_one(base, current, items, name, validate):
    require(0 <= time.time() - base["start"] <= 180, "Expired observation window")
    require(base["identity"] == current, "Node, kubelet or certificate changed")
    node = current["node"]
    candidates = []
    for obj in items:
        meta, spec = obj["metadata"], obj["spec"]
        if (
            spec["signerName"] != "kubernetes.io/kubelet-serving"
            or spec["username"] != "system:node:" + node
        ):
            continue
        if meta["name"] in base["seen"]:
            require(base["seen"][meta["name"]] == meta["uid"], "Reused CSR name")
            continue
        require(meta["uid"] not in base["seen"].values(), "Reused CSR UID")
        candidates.append(obj)
    require(len(candidates) == 1, "Expected exactly one new serving request for this node")
    obj = candidates[0]
    meta, spec = obj["metadata"], obj["spec"]
    require(
        meta["name"] == name
        and re.fullmatch(r"csr-[a-z0-9-]+", name)
        and meta["uid"]
        and meta["resourceVersion"],
        "Unexpected CSR identity",
    )
    require(not meta.get("deletionTimestamp") and not obj.get("status"), "CSR not Pending")
    created = datetime.fromisoformat(meta["creationTimestamp"]).timestamp()
    require(base["start"] < created <= time.time(), "Outside observation window")
    require(
        spec.get("extra", {}).get("authentication.kubernetes.io/credential-id")
        == ["X509SHA256=" + current["client"]],
        "Kubelet client credential mismatch",
    )
    csr = validate(spec, {node: {ip_address(current["ip"])}})
    san = csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    require(
        len(csr.extensions) == 1
        and len(csr.subject) == 2
        and len(san) == 2
        and san.get_values_for_type(x509.DNSName) == [node]
        and sorted(spec["usages"]) == ["digital signature", "server auth"],
        "Unexpected serving profile",
    )
    digest = hashlib.sha256(json.dumps([base, obj], sort_keys=True).encode()).hexdigest()
    return obj, digest


def selective(args):
    current = identity(args.node)
    items = check.get("csr")["items"]
    if not args.baseline:
        seen = {o["metadata"]["name"]: o["metadata"]["uid"] for o in items}
        with args.snapshot.open("x") as out:
            json.dump(dict(start=time.time(), identity=current, seen=seen), out)
        print("Observation started", current)
        return
    base = json.loads(args.baseline.read_text())
    validator = runpy.run_path(str(ROOT / "scripts/k8s/metrics.py"))

    require(validator["CLUSTER"] == LAB, "Unexpected approval context")

    def review(state, objects):
        return review_one(base, state, objects, args.csr, validator["validate_serving"])

    obj, digest = review(current, items)
    meta = obj["metadata"]
    print("Reviewed", args.csr, meta["uid"], meta["resourceVersion"], current, "SHA256", digest)
    if args.approve_reviewed is None:
        return
    require(args.approve_reviewed == digest, "Review changed")
    obj, again = review(identity(args.node), check.get("csr")["items"])
    require(again == digest, "CSR changed before approval")
    validator["approve_reviewed"](obj)
    print("Approved", args.csr)


def dns():
    # Use a node network namespace. The application and webhook deny DNS egress.
    resolver = check.get("svc", "kube-dns", ns="kube-system")["spec"]["clusterIP"]
    expected = check.get("svc", "devops-demo", ns="devops-v2")["spec"]["clusterIP"]
    probe = r"""
use strict;
use IO::Socket::INET;
my $s = IO::Socket::INET->new(PeerAddr=>$ARGV[0], PeerPort=>53, Proto=>"udp") or die;
my $name = join("",map {pack("C",length($_)).$_} qw(devops-demo devops-v2 svc cluster local));
my $id = int(rand(65536));
alarm 4;
$s->send(pack("n6",$id,256,1,0,0,0).$name.pack("Cnn",0,1,1));
my $buf;
$s->recv($buf,4096) or die;
my ($reply,$flags,$questions,$answers) = unpack("n4",$buf);
die unless $reply==$id && ($flags & 15)==0 && $answers>0;
die unless index($buf,inet_aton($ARGV[1]),12+length($name)+5)>=0;
print "OK";
"""
    for name in sorted(NODES):
        require(
            docker("exec", name, "perl", "-e", probe, resolver, expected) == "OK",
            "DNS query failed on " + name,
        )
    print("DNS via", resolver, "returned", expected, "on all three nodes")


def health():
    bad = []
    pods = check.get("pods", "-A")["items"]
    for pod in pods:
        if (
            pod["metadata"]["namespace"]
            not in ("monitoring", "lab-edge", "devops-v2", "kube-system", "local-path-storage")
            or pod.get("status", {}).get("phase") == "Succeeded"
        ):
            continue
        if not any(
            c["type"] == "Ready" and c["status"] == "True"
            for c in pod.get("status", {}).get("conditions", [])
        ):
            bad.append(pod["metadata"]["name"])
    require(not bad, "Waiting for " + ", ".join(bad))
    for ns, name, minimum in (
        ("kube-system", "ds/kube-proxy", 3),
        ("kube-system", "ds/kindnet", 3),
        ("kube-system", "deploy/coredns", 2),
        ("kube-system", "deploy/metrics-server", 1),
        ("local-path-storage", "deploy/local-path-provisioner", 1),
        ("devops-v2", "deploy/devops-demo", 3),
        ("lab-edge", "deploy/traefik", 2),
        ("monitoring", "deploy/lab-receiver", 1),
    ):
        state = check.get(name, ns=ns).get("status", {})
        require(state.get("numberReady", state.get("readyReplicas", 0)) >= minimum, name)
    claims = check.get("pvc")["items"]
    require(
        len(claims) >= 4 and all(x.get("status", {}).get("phase") == "Bound" for x in claims), "PVC"
    )
    hpa = check.get("hpa", "devops-demo", ns="devops-v2").get("status", {})
    cpu = next(
        (
            m["resource"].get("current", {}).get("averageUtilization")
            for m in hpa.get("currentMetrics", [])
            if m.get("resource", {}).get("name") == "cpu"
        ),
        None,
    )
    require(cpu is not None, "HPA CPU unknown")
    print("HPA CPU %", cpu, "replicas", hpa.get("currentReplicas"))
    dns()
    print("HTTP", check.traffic(3))
    try:
        check.http.open(
            Request("http://127.0.0.1:18081/metrics", headers={"Host": "app.lab.test"}), timeout=4
        )
    except HTTPError as error:
        require(error.code == 404, "Unexpected metrics status")
    else:
        raise RuntimeError("Metrics exposed")
    check.status()
    with check.forward("lab-prometheus", 9090) as api:
        alerts = api("/api/v1/alerts")["data"]["alerts"]
        print("alerts", [(a["labels"]["alertname"], a["state"]) for a in alerts])
        require(not alerts, "Active alerts")
    auth = check.grafana_auth()
    with check.forward("monitoring-grafana", 80) as api:
        for uid in ("lab-prom", "lab-loki"):
            require(
                api("/api/datasources/uid/" + uid + "/health", headers=auth)["status"] == "OK", uid
            )
        dashboards = sorted((ROOT / "monitoring/dashboards").glob("*.json"))
        require(len(dashboards) == 5, "Expected five dashboard files")
        for file in dashboards:
            expected = json.loads(file.read_text())
            obj = api("/api/dashboards/uid/" + expected["uid"], headers=auth)["dashboard"]
            require(
                obj["title"] == expected["title"]
                and [p["targets"][0]["expr"] for p in obj["panels"]]
                == [p["targets"][0]["expr"] for p in expected["panels"]],
                file.name,
            )
            print(obj["title"], len(obj["panels"]))


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--node", choices=sorted(NODES))
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--csr")
    parser.add_argument("--approve-reviewed")
    parser.add_argument("--approve-serving", nargs="+", metavar="CSR_NAME")
    parser.add_argument("--wait", type=int, default=0, help="Retry budget in seconds")
    for option in ("--node", "--snapshot", "--baseline", "--csr", "--approve-reviewed"):
        if sum(arg.split("=", 1)[0] == option for arg in sys.argv[1:]) > 1:
            parser.error("Repeated " + option)
    args = parser.parse_args()
    require(not sys.flags.optimize, "Do not use python -O")
    if any(
        v is not None
        for v in (args.node, args.snapshot, args.baseline, args.csr, args.approve_reviewed)
    ):
        snapshot = (
            args.snapshot
            and not args.baseline
            and args.csr is None
            and args.approve_reviewed is None
        )
        selection = args.baseline and args.csr and not args.snapshot
        if not args.node or args.approve_serving or args.wait or not (snapshot or selection):
            parser.error(
                "Use --node with --snapshot FILE or --baseline FILE --csr NAME [--approve-reviewed SHA256]"
            )
        return selective(args)
    if args.wait < 0:
        parser.error("--wait must be nonnegative")
    end = time.monotonic() + args.wait
    while True:
        try:
            addresses = preflight()
            approval, args.approve_serving = args.approve_serving, None
            certificates(addresses, approval)
            health()
            print("PASS v2")
            return
        except (
            RuntimeError,
            AssertionError,
            subprocess.SubprocessError,
            URLError,
            HTTPException,
            ConnectionError,
            TimeoutError,
            json.JSONDecodeError,
        ) as exc:
            if isinstance(exc, HTTPError) and exc.code in (401, 403):
                raise
            if time.monotonic() >= end:
                raise
            print("Not ready", type(exc).__name__, str(exc)[:140], flush=True)
            time.sleep(min(15, max(0, end - time.monotonic())))
            if time.monotonic() >= end:
                raise


if __name__ == "__main__":
    main()
