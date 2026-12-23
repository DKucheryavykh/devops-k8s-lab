# Изолированная проверка CEL

Только для отдельного одноразового kind. Каталог не включён в Application
или установку Foundation. Не применять к рабочим кластерам. Нужны
kind, Docker, kubectl, Helm, Python 3 с PyYAML. Запуск из корня проекта
после проверки ресурсов и отсутствия одноимённого кластера.

```bash
set -euo pipefail
umask 077
work=$(mktemp -d)
export KUBECONFIG="$work/kubeconfig"
name=devops-lab-policy-test
clusters=$(kind get clusters)
if grep -Fxq "$name" <<< "$clusters"; then exit 1; fi
kind create cluster --name "$name" --kubeconfig "$KUBECONFIG" \
  --image kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5 \
  --wait 120s
# До запуска установить только CRD HTTPRoute v1 из Gateway API v1.7.1,
# сверив standard-install с scripts/k8s/checksums. Загрузить A через crictl pull.
kubectl --context kind-$name label node "$name-control-plane" lab.dev/worker=true
python3 -m scripts.policy.fixture
python3 -m scripts.k8s.policy_test
```

Для fixture нужен regctl. B отличается аннотацией манифеста, не подписан.
В Git разрешён только A. Второй digest добавляется в память тестовым
скриптом. Проверка семи политик оставляет Deny в одноразовом кластере.
В Git bindings используют Deny + Audit. Warn формируется только в тесте. Для Argo CD запустить один раз
`bash scripts/policy/test_foundation.sh` при наличии тестового образа A.
Репозиторий HTTPS действует сутки. Порядок Manual Sync и ограничения
описаны в [отчёте](../../docs/audit/stage-5-3-3-b-2.md).
Сравнивать API перед обновлением через
`kubectl --context kind-$name get --raw /openapi/v2 | python3 -m scripts.policy.fields`.
Защищены UPDATE существующих объектов, кроме subresources.
При изменении API требуется повторная проверка списка полей.

Из корня после установки инструментов из scripts/ci/security.lock
запустить `bash scripts/ci/gitops-scan.sh`. Сканируется дерево GitOps
без подмены роли, Foundation и обе части Helm chart.
