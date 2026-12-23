# 5.3.3.C.3 — PASS подготовки

Защищённая origin/main 9626da3feaa482abe2d20dbd66aaf441e485cdf8 (R).
Ветка feature/gitops-promotion-prep от R. Локальная main не перемещалась.
Кластер devops-lab-v2 только чтение и dry-run. Узлы 3/3 Ready, Synced/Healthy,
3/3 A, HPA 1%/65%, Gateway 200, Prometheus 29/29 UP.

- PASS. Trivy B, база 2026-12-23 07:13:21 UTC, 53 HIGH по пакетам,
  те же 16 уникальных ID, исправлений нет, CRITICAL 0. policy.py blocked 0.
  Остаточный риск сохраняется. Конфигурация 10/10, 13 LOW, 15 MEDIUM.
  Ruff, Gitleaks и git diff --check пройдены.
- PASS. В Git-кандидате только два полных адреса GHCR, без тегов.
  A sha256:9695d2ddf52feedf3aaac891e25ddaf0a473047aff3e4e7df2f1d907fd5a2dfc
  и B sha256:dfe89c293e7782cb5d6b6ee490056bbbec03bcf3df51de3f6bd652b647886c11.
  Подписи и provenance проверены ранее в 5.2.3 и C.2. CEL проверяет обе
  ссылки, подпись самостоятельно не проверяет. Допуск новых образов требует
  проверки Cosign, provenance, SBOM и одобрения изменения закреплённых ссылок.
- PASS. Реальное выражение lab-deny-image в изолированной библиотеке
  cel-python 0.4.0, 4/4 ALLOW включая B → A и 8/8 DENY (два тега, чужой
  репозиторий, неизвестный digest в обеих позициях). Первая проба имела
  неполный контекст, добавлены имя app и списки контейнеров.
  Это не проверка активного A+B в Kubernetes. Действующая политика
  при server dry-run допускает A и отклоняет B по lab-deny-image.
- FAIL прямого SSA политики из-за конфликта allowedImages с kubectl-create.
  PASS адресного JSON Patch в server dry-run с test на resourceVersion
  и исходную переменную. Только allowedImages меняется. Не применять force.
  Application dry-run меняет только две ссылки. Helm diff пяти ресурсов
  меняет исключительно image. У обоих SHA идентичен Chart. Сохранить
  restartedAt, checksum/config, HPA ignoreDifferences, RespectIgnoreDifferences,
  patch пяти имён, Platform 3, prune=false. После допуска повторно проверить
  фактический Argo diff и допуск B до обновления Application.

## Порядок после согласования

1. Отдельный PR допуска. Файлы gitops/admission/policies.yaml,
   scripts/policy/{split,reconcile,annotation_test,release_probe}.py,
   scripts/k8s/policy_test.py и этот отчёт. После CI и согласования
   адресно обновить только allowedImages с указанными test. Проверить
   Deny + Audit, отсутствие type warnings, dry-run B и отказ третьему digest.
2. Отдельный PR продвижения только gitops/devops-v2/application.yaml.
   Подготовлен вне Git в ~/gitops-preflight.vH6MjFbB/c3/promote-b.patch,
   git apply --check успешен. После обновления ветки повторить проверку
   и применить патч только к рабочему дереву. Значения Helm берутся из
   valuesObject. targetRevision указывает на R, а не на будущий merge.
   Не брать новые образы из CI служебных PR.
3. До согласованной смены Application запустить из корня
   python3 -m scripts.policy.release_probe --seconds 600 с выводом в файл
   вне Git. После обновления Application автоматизация запустит rollout.
   После стабилизации использовать python3 -m scripts.policy.release_probe
   --verify B с KUBECONFIG=$HOME/.kube/devops-lab-v2.yaml. Наблюдатель
   испытан на A, 8/8 HTTP 200, 3/3 совпадения imageID, CRI config ID и HTTP.
   Для B необходим release=B. Смесь A/B допустима только во время перехода.
4. PASS при нуле ошибок, стабильных UID восьми ресурсов, ClusterIP,
   Synced/Healthy, всех Ready с целевой версией, CPU HPA и 29/29 UP.
   При нарушении остановить продвижение. После согласования git revert -m 1
   merge-коммита только PR продвижения с проверкой первого родителя,
   через PR вернуть прежний targetRevision 9a6ed506… и A. Продвинуть
   Application из rollback PR, проверить --verify A. Оставить A+B.
   Прямые изменения Deployment не нужны.

Фактическое применение, rollout, rollback и удалённый CI не выполнялись.
