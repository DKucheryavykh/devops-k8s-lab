# 5.3.3.A — GitOps Configuration Hardening

## Исходное состояние

main 502f4ee3f019f07e0e556bd9bc6ad660e5ca26bb. Уже изменены отчёты 5.2.2, 5.3.2,
не отслеживается 5.2.3. Принятый 5.3.2 сохранён без редактирования, SHA-256
780fbc0380324b80c8fa3f56b2b2a05e855e92c62a1e65416eb9f8c0f1e35f1a.
PASS. Узлы 3/3 Ready, Argo CD 4/4, Synced/Healthy, devops-demo 3/3,
HPA 1%/65%, Service 10.96.164.32, Gateway Programmed, один HTTP 200,
Prometheus 29/29 UP, alerts 0. Нагрузочные тесты не выполнялись.

## Проверка GitOps

values.yaml фиксирует true и strict как строки. registration.py формирует
регистрацию devops-v2-local без токенов через stdin. install.sh выполняет
её после namespace и до Helm. Повторное чтение проверяет единственную
регистрацию с project devops-lab, URL локального API, namespace devops-v2,
clusterResources=false и пустым config. Несоответствие, конфликт или ошибка
API прерывают запуск. Существующий объект не перезаписывается. Установка
с существующей Application запрещена. Не запускать Helm напрямую с этими
values без предварительной регистрации.

PASS. На действующей установке проверены регистрация, проекты, настройки,
Application, RBAC, четыре ClusterIP и готовность компонентов. Через
loopback и проверенный сертификат ответы /, /healthz и /api/version 200,
анонимный /api/v1/applications 401. Без записи в целевые ресурсы.

## Инвентаризация и защита

| Путь | Поведение |
|---|---|
| scripts/k8s/bootstrap.sh | Только создание нового kind с новым kubeconfig. Отказ для существующего кластера. Проверка отсутствия namespace приложения и Argo CD после создания, повторная проверка CRD до helm install с явным контекстом. Нет upgrade или takeover |
| scripts/k8s/verify.py | rollout содержит Helm upgrade/rollback, drain вызывает rollout restart. Эти проверки, deletion, readiness и liveness разрешены исключительно на acceptance. Проверяются контекст, состав узлов, отсутствие CRD Argo CD и tracking, Helm release-name. До выполнения набора и при прямом вызове. Ошибки API прерывают проверку |
| monitoring/scripts/install.sh | Удалены сборка и импорт 2.0.0-obs и Helm upgrade приложения. Остаются preload, Traefik и стек мониторинга |
| monitoring/scripts/check.py | Удалены изменяющие HPA и доступность старые сценарии scale и alert. Явный отказ до обработки даже смешанного списка. Для временных клиентов policies используется 2.0.0-local из bootstrap. Status и проверки мониторинга остаются доступными |
| monitoring/scripts/stack.sh | Независимый helm upgrade --install monitoring, ServiceMonitor, Loki, Alloy, receiver и dashboards. Нет правок восьми объектов приложения |
| gitops/argocd/install.sh | Только Foundation. Не обновляет действующую установку с Application. Существующие CRD и namespace проверяются по владельцу |
| gitops/argocd/check.sh | По умолчанию adopted. Для новой Foundation empty. Опциональный --network отдельно запускает временный checkout закреплённого SHA внутри repo-server |
| Другие | CI template/lint не пишут в кластер. metrics.py обслуживает Metrics Server и CSR, recover.py проверяет инфраструктуру, import/preload работают с кэшем. Вызовов Helm uninstall в скриптах не найдено. Старые инструкции в исторических отчётах не являются runbook |

Выбрана статическая блокировка для основного кластера. Пропажа Application,
недоступность API или удаление tracking-id не разрешают запись. Параметра
обхода нет. Независимые операции мониторинга и edge не заблокированы.
Для аварийного возврата действует gitops/devops-v2/README.md. Требуются
согласование, остановка операций, отзыв всех полномочий записи Argo CD,
подтверждённые отказы по именам, проверка состояния и утверждённый план
для единственного Helm-оператора. Автоматического отката нет.

## Результаты

- PASS. 18 offline-тестов, включая отсутствие записи при конфликте,
  дубликатах, ошибке API, ложном acceptance и частичной регистрации.
  Повторное использование точной записи без перезаписи, разрешённый
  status и независимый monitoring проверены. Первый запуск 17/18,
  тест ожидал stderr вместо stdout у отказа bootstrap. Исправлена
  проверка каналов вывода. Действия Helm и записи в кластер не запускались.
- PASS. SHA-256 argo-cd 10.20.12 проверен, helm lint --strict и
  helm template с post-render прошли. 32 объекта, четыре внутренних
  Service, нет ClusterRole, ClusterRoleBinding, Ingress и Application.
  Три значения в отрендеренном ConfigMap совпадают с живой конфигурацией.
- PASS. bash -n, git diff --check и scripts/ci/validate.sh. Ruff 20 файлов,
  pytest 31 passed, coverage 92.42%, Compose config, Helm lint/template,
  kubeconform 56/56 включая 9 GitOps-объектов, promtool 7 правил и
  unit-тесты, actionlint. Расширен охват Ruff и kubeconform.
- PASS. Gitleaks по истории и каталогу не нашёл утечек.
- FAIL по критерию отсутствия HIGH. Отдельный trivy config v0.77.0 для
  gitops обнаружил в неизменённом patch.yaml две HIGH KSV-0056
  (Service и NetworkPolicy) и две MEDIUM KSV-0048/0049 (Deployment и
  ConfigMap). Разрешения ограничены patch и resourceNames, но допускают
  изменение маршрутизации, изоляции и шаблона Pod. Для рендера Foundation
  12 LOW, 12 MEDIUM, 0 HIGH/CRITICAL. Анализ конфигураций не равнозначен
  сканированию образов. Отдельное сканирование gitops не входит в текущий
  scripts/ci/scan.sh. Исключения не добавлены и проверка CI не ослаблена.
- NOT TESTED. Установка с нуля в отдельном кластере, отказ на каждой
  стадии реальной установки, режим empty на новом кластере, необязательный
  сетевой тест, аварийный возврат и удалённый CI. По условиям этапа
  проверены локальный рендер, имитация отказов и read-only runtime.

## Риски и план, без исполнения

1. Patch Deployment позволяет менять контейнер, команду и ссылки на Secret
   косвенно. Отдельно оценить admission policy для разрешённого digest,
   полей Pod template, селекторов и сетевых границ. Проверить в изоляции.
2. При потере регистрации возможен возврат ко встроенной цели. Не удалять
   запись при включённой цели. Исключить параллельное обслуживание.
   Скрипты не ограничивают сторонние Helm-клиенты, старые checkout и
   прямой kubectl. Независимые права операторов требуют отдельного контроля.
3. Сначала внедрить наблюдение drift и уведомления о ComparisonError,
   OutOfSync, Missing и недоступности цели. Отдельно проверить исключение
   HPA replicas. Application закреплена на SHA. Изменение файла в Git
   требует отдельного обновления объекта Application.
4. После согласования проверить Automated Sync только для одобренной
   ревизии в изоляции, без prune. Затем отдельно проверить Self-Healing
   на обратимом изменении разрешённого поля. Patch-only не создаст
   удалённый ресурс. При Missing остановить продвижение и эскалировать,
   не расширять права автоматически.
5. GitOps rollback через Git revert, проверку подписанного digest и
   рендера, PR, согласованное обновление Application и проверку
   Synced/Healthy, UID, HPA, HTTP, Prometheus и логов. Проверить
   остановку автоматизации при инциденте до возврата. Prune вне плана.
6. Backlog: проверить graceful shutdown старых Pod, сопоставить Killing,
   readiness, удаление EndpointSlice и завершение Gunicorn. В будущих
   тестах записывать time.monotonic_ns() для начала, окончания и каждого
   события одного наблюдателя. UTC оставлять для корреляции журналов.

Runtime не менялся. Digest, targetRevision, RBAC и режим Manual Sync
сохранены. Никаких commit, push, merge, повторного Sync и перехода к B.

## Предлагаемый состав коммита

`feat: harden GitOps foundation and guard application ownership`

- README.md
- docs/audit/stage-5-3-3-a.md
- gitops/argocd/README.md
- gitops/argocd/check.sh
- gitops/argocd/install.sh
- gitops/argocd/registration.py
- gitops/argocd/values.yaml
- gitops/argocd/verify.py
- gitops/devops-v2/README.md
- monitoring/scripts/check.py
- monitoring/scripts/install.sh
- scripts/ci/validate.sh
- scripts/k8s/bootstrap.sh
- scripts/k8s/verify.py
- tests/test_gitops_guards.py
