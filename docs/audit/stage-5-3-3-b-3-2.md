# 5.3.3.B.3.2 — PASS подготовки

Основной кластер не менялся. Synced/Healthy, operation отсутствует,
автоматический режим выключен. Git-кандидат в рабочем дереве.
Сохранены digest 9695d2dd… и фактическая роль patch пяти объектов.
Рендер соответствует исходникам проверенного 9a6ed506934bee582c30bdf40f9eac4134c6c2b7.
Этот SHA фиксируется в следующем PR. Новый commit не становится своей целью.

## Доказательства

- PASS. Server-Side Apply с dry-run без force для 19 управляющих объектов
  (Application, четыре RBAC, семь политик и семь bindings) и трёх Platform.
  Совпали UID, поля конфигурации и аннотации, служебные managedFields,
  resourceVersion и status не сравнивались. Первичный конфликт matchConstraints
  с kubectl-create устранён явными текущими defaults Equivalent и двумя
  пустыми selectors. Семь Deny + Audit, failurePolicy Fail.
- PASS. Ещё пять объектов в модели Argo CD. Клиентское слияние с dry-run
  API, ожидаемым tracking-id и текущими replicas HPA сохранило конфигурацию.
  Исключена служебная last-applied. Это моделирование, Sync не выполнялся.
- FAIL для неподдерживаемого прямого применения. Сырой клиентский apply
  рендера снял бы tracking пяти объектов. SSA HTTPRoute конфликтует с helm
  по parentRefs и rules. Обычный apply 14 admission-объектов предупредил
  о недостающей last-applied. Не применять рендер вручную или с force.
- PASS. Grafana datasource lab-loki через локальный port-forward и внутренний
  proxy вернул пять старых HTTP 200 из devops-v2. После GET через Gateway
  найдена запись того же Pod devops-demo-575cc56596-t6n62 с timestamp
  1798008064190686241 нс после начала запроса 1798008064187449393 нс.
  Корреляция по времени, Pod и статусу без уникального request ID.
- PASS. Будущий патч только в server dry-run совпал с локальным preview.
  APP_MESSAGE допускается CEL, ConfigMap до и после пробы идентична.
  Реальный drift и Self-Healing NOT TESTED по условиям этапа.
- PASS. Ruff, git diff --check, Gitleaks, kubeconform 16/16,
  четыре отрицательные пробы CI, Trivy GitOps 10/10 файлов активного дерева,
  13 LOW, 15 MEDIUM, 0 HIGH/CRITICAL. Удалённый CI не запускался.

## Предлагаемый commit

- gitops/admission/{README.md,bindings.yaml,policies.yaml}
- gitops/argocd/README.md
- gitops/devops-v2/{README.md,application.yaml,automation.patch}
- scripts/ci/validate.sh
- scripts/policy/{reconcile.py,drift_preview.py}
- docs/audit/stage-5-3-3-b-3-2.md

После ревью и CI публиковать ручную конфигурацию. Для включения нужен отдельный
PR и разрешение. Зафиксировать enabled и selfHeal true при prune и allowEmpty
false, обновить строгую проверку CI, убедиться в пустом diff. Под наблюдением
проверить только APP_MESSAGE и возврат без rollout. Остановиться при ошибке.
Подробности в gitops/devops-v2/README.md. Без create восстановление удалённых
объектов требует оператора. Старые checkout организационно не заблокированы.
