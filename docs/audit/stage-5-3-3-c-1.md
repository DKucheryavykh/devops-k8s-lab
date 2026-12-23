# 5.3.3.C.1 — PASS подготовки

main 71517688f521b9c3498c54d4ef533e282987bada совпадает с защищённой main.
3 узла Ready, приложение 3/3, Synced/Healthy, HPA 1%/65%, Prometheus 29/29.
У всех трёх Pod imageID A sha256:9695d2ddf52feedf3aaac891e25ddaf0a473047aff3e4e7df2f1d907fd5a2dfc.
GET / через Gateway у A возвращает service, hostname, environment, message.
У B добавлено release=B. Отсутствие поля само по себе не подтверждает A.
Сверять hostname с Pod и его imageID.

Изменены app/app.py, tests/test_app.py, scripts/ci/smoke.sh и этот отчёт.
9 тестов Flask, Ruff, bash -n, git diff --check прошли. Проверка тела smoke
приняла B и отклонила A. В памяти проверены членство A и условного B
в двухэлементном списке и обратимый рендер с единственным отличием image.
Это не выполнение CEL. Образ B, удалённый CI и runtime пока не проверены.

## После согласования

1. Отдельный защищённый PR приложения без изменения GitOps. Проверить validate,
   Trivy, smoke и SBOM. После merge взять SHA R и digest B именно из main run R.
   Сверить OCI digest, SBOM, config ID, Cosign через scripts/ci/verify-image.sh
   и gh attestation verify с repository, source-digest R, refs/heads/main и
   signer .github/workflows/ci.yml по образцу ci.yml. Отказ при несовпадении.
2. Отдельный PR для allowedImages в gitops/admission/policies.yaml.
   Только точные ссылки A и B после проверки подписи. CEL проверяет старый
   и новый image. Сохранить оба до закрытия окна отката. Проверить diff
   и после одобрения обновить только политику. На стенде проверить обе
   стороны и отказ для третьего digest. В основном кластере dry-run с
   сохранением restartedAt. Не менять bindings, patch RBAC и HPA.
3. Отдельный PR продвижения меняет только gitops/devops-v2/application.yaml
   на R и B. Проверить chart из R, diff только image. Не брать digest из
   последующих сборок документации или GitOps. После разрешения применить
   Application. Путь helm/devops-demo не включает родительский Application.
   Фиксированный SHA требует явного продвижения. Deployment меняет Argo CD.
4. Для rollback создать ветку от main, git revert -m 1 <merge-commit PR продвижения>
   с проверкой первого родителя. Для обычного коммита использовать git revert
   без -m. Через PR вернуть targetRevision 9a6ed506934bee582c30bdf40f9eac4134c6c2b7
   и digest A, сохранив допуск A+B. После CI и разрешения повторно применить
   Application из rollback-коммита. Его SHA не подставлять как собственный
   targetRevision. Не пересобирать A и не откатывать CEL.

PASS для каждого направления требует Synced/Healthy, всех Ready Pod с
целевыми imageID и HTTP-маркером, сохранения UID восьми объектов и ClusterIP,
HPA с CPU, 29/29 UP, без новых аварийных алертов. Непрерывные HTTP-пробы
через Gateway с monotonic до и после обоих переходов, ноль ошибок и таймаутов,
p50/p95/p99. В ходе rollout допустима смесь A/B. Сохранить maxUnavailable=0,
RespectIgnoreDifferences и исключение replicas. При нарушении остановить
продвижение и согласовать откат. Старые тестовые fixtures с проверкой
одноэлементного allowlist требуют адаптации перед тестами A+B.
