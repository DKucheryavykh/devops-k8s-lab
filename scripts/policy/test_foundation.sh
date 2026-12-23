#!/usr/bin/env bash
# Run once only in the disposable, single-node CEL cluster. No public ports.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
: "${KUBECONFIG:?set a dedicated test kubeconfig}"
[[ $KUBECONFIG != *:* ]]
ctx=kind-devops-lab-policy-test
k(){ timeout 35 kubectl --context "$ctx" "$@"; }
[[ $(k get nodes -o name) == node/devops-lab-policy-test-control-plane ]]
names=$(k get namespace argocd --ignore-not-found -o name)
[[ -z $names ]]
d=$(mktemp -d)
trap 'rm -rf -- "$d"' EXIT
chart=${1:-"$d/chart.tgz"}
if [[ ! -f $chart ]]; then
  curl --proto '=https' --proto-redir '=https' --max-time 80 -fsSL \
    https://github.com/argoproj/argo-helm/releases/download/argo-cd-10.20.12/argo-cd-10.20.12.tgz -o "$chart"
fi
echo "f97db3ace770f5e137a21fe0faaa4b5b849276991c4062c1e88ace8b6c147d22  $chart" | sha256sum -c -
mkdir "$d/repo"
helm package helm/devops-demo -d "$d/repo"
helm repo index "$d/repo"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj '/CN=charts.default.svc' \
  -addext 'subjectAltName=DNS:charts.default.svc' -keyout "$d/key" -out "$d/cert" 2>"$d/openssl-log"
k -n default create secret tls test-chart-tls --cert="$d/cert" --key="$d/key"
k -n default create configmap test-chart --from-file="$d/repo"
k -n default create -f - <<'YAML'
apiVersion: v1
kind: Service
metadata: {name: charts}
spec:
  selector: {app: charts}
  ports: [{port: 8443, targetPort: 8443}]
---
apiVersion: v1
kind: Pod
metadata:
  name: charts
  labels: {app: charts}
spec:
  automountServiceAccountToken: false
  securityContext:
    runAsNonRoot: true
    runAsUser: 10001
    seccompProfile: {type: RuntimeDefault}
  containers:
    - name: charts
      image: ghcr.io/dkucheryavykh/devops-k8s-lab@sha256:9695d2ddf52feedf3aaac891e25ddaf0a473047aff3e4e7df2f1d907fd5a2dfc
      imagePullPolicy: Never
      securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: [ALL]}}
      resources:
        requests: {cpu: 10m, memory: 32Mi}
        limits: {cpu: 100m, memory: 64Mi}
      command: [python, -B, -c]
      args:
        - |
          import http.server as h, ssl, os
          os.chdir('/chart')
          s=h.HTTPServer(('',8443),h.SimpleHTTPRequestHandler)
          ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
          ctx.load_cert_chain('/tls/tls.crt','/tls/tls.key')
          s.socket=ctx.wrap_socket(s.socket,server_side=True)
          s.serve_forever()
      volumeMounts:
        - {name: chart, mountPath: /chart, readOnly: true}
        - {name: tls, mountPath: /tls, readOnly: true}
  volumes:
    - name: chart
      configMap: {name: test-chart}
    - name: tls
      secret: {secretName: test-chart-tls}
YAML
k create -f gitops/argocd/namespace.yaml
python3 - <<'PY' | k -n argocd create -f -
import sys,json
sys.path.insert(0,'gitops/argocd')
import registration as reg
print(json.dumps(dict(apiVersion="v1",kind="Secret",metadata=dict(name=reg.NAME,labels={reg.LABEL:"cluster"}),stringData=reg.TARGET)))
PY
timeout 225 helm --kube-context "$ctx" install argocd "$chart" -n argocd -f gitops/argocd/values.yaml \
  --set-file 'configs.tls.certificates.charts\.default\.svc='"$d/cert" \
  --post-renderer "$PWD/gitops/argocd/post-render" --wait --timeout 200s > "$d/result"
sed 's#https://github.com/DKucheryavykh/devops-k8s-lab.git#https://charts.default.svc:8443#' gitops/argocd/projects.yaml | k apply -f -
k -n argocd get pods
