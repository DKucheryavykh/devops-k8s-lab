# 5.3.3.B.1 — Admission Control & Least Privilege

Ветка feature/gitops-hardening от e95db669b5a833319cce2cb6ca348b32b75676e9.
Три прежних отчёта сверены SHA-256. WSL 12 CPU, 15 GiB, доступно 10 GiB,
930 GiB на диске, inotify 512. Docker 29.10.2, kind 0.33.0. До испытаний
два кластера и шесть узлов. В основном кластере выполнен только discovery
admissionregistration.k8s.io/v1, оба типа доступны.

## Контрольная точка испытаний

Одноразовый devops-lab-policy-test, v1.37.0, один control-plane Ready,
127.0.0.1:37717, отдельный контекст и kubeconfig. Использован локальный
кэш образа node с проверенным ID 1aac8018c42e. Одна выборка Docker после
тестов 12.16% CPU, 657.5 MiB. Ноль Pod приложения, без мониторинга и Argo CD.
Минимальные объекты получены из рабочего Helm chart с valuesObject из Git.
Deployment масштабирован до нуля только в fixture. Все пробы изменений
выполнены как server dry-run. Проверены все 4 политики с failurePolicy Fail,
observedGeneration 2, expressionWarnings отсутствуют. После теста 0 bindings.

| Фаза | ALLOW без предупреждения CEL | ALLOW с предупреждением CEL | DENY CEL |
|---|---:|---:|---:|
| Без binding | 38 | 0 | 0 |
| Warn + Audit | 11 | 27 | 0 |
| Deny + Audit | 11 | 0 | 27 |
| Снятие администратором | 38 | 0 | 0 |

PASS. 152 результата без проб ожидания распространения. Для каждого
отказа проверен маркер правила и ответ ValidatingAdmissionPolicy с
denied request. Сбор событий audit backend не проверялся.
В первых прогонах privileged конфликтовал с allowPrivilegeEscalation=false
на уровне схемы, затем Warn показал no such key: subResource на основных
ресурсах. Исправлены fixture и matchConditions. Исключение подресурсов
обеспечивают точные resourceRules. Первичные ошибки не зачтены как DENY.

## Матрица проверок

| Объект | ALLOW при Deny | DENY при Deny |
|---|---|---|
| Общие | tracking на каждом из пяти объектов, другая ConfigMap, тот же объект в default | — |
| Service | tracking | selector, NodePort, port, externalIPs |
| NetworkPolicy | tracking обеих | изменение охвата default deny, ingress allow-all, egress allow-all |
| Deployment | tracking, /scale, /status, checksum/config | UID 0, privileged, writable root, другой ServiceAccount, automount токена, Secret в env и envFrom, обычный и projected volume, imagePullSecrets, sidecar, initContainer, command, тег, чужой digest и репозиторий |
| ConfigMap | tracking, допустимый APP_MESSAGE | смена APP_ENV, лишний ключ, сообщение >256 символов, binaryData |

Tracking посчитан один раз для каждого ресурса. Исходный digest из
gitops/devops-v2/application.yaml принят при разрешённых UPDATE.
В Warn для трёх альтернативных ссылок на образ возвращены одновременно
lab-deny-pod-spec и lab-deny-image. В Deny API сообщил первое нарушение
lab-deny-pod-spec. Наличие маркера именно политики обязательно.
Проверка subresources моделирует операции API администратора, не является
запуском HPA или реальным Argo CD Sync. Другие namespace/имена проверены
на ConfigMap. Снятие bindings проверено cluster administrator тестового kind,
без выдачи новых прав. После снятия сохранились четыре политики без действия.
Одноразовый кластер затем удалён. kind get clusters вернул только
devops-lab-audit и devops-lab-v2. В основных кластерах записей не было.

## Применимость и границы

Четыре ValidatingAdmissionPolicy и четыре Binding по API v1. Область
только devops-v2, имена devops-demo, devops-demo-config,
devops-demo-deny и devops-demo-http, GVR каждого вида и UPDATE.
Клиентский PATCH здесь является UPDATE. Не затрагиваются CREATE,
DELETE, дополнительные политики других имён, Pod напрямую и права
обходных клиентов. Для безопасного начала нужен доверенный baseline.
Сравнение oldObject сохраняет в том числе существующие ошибки.
Администратор может отключить binding. Аудит изменений binding и RBAC
администратора нужен отдельно. Fail при ошибке оценки может заблокировать
штатное обновление. Нужны независимый аварийный доступ и тест отката.

Service сохраняет всю spec и labels. NetworkPolicy сохраняют spec.
Deployment сохраняет PodSpec целиком, включая оба securityContext,
serviceAccountName, env, ссылки Secret, volumes, hooks и probes. Также
фиксируются метки Pod и доступна только аннотация checksum/config из
64 символов hex. Не заморожены все поля Deployment, например стратегия
rollout. В ConfigMap допустимы только APP_ENV=kubernetes и APP_MESSAGE
до 256 символов. Содержание сообщения не проверяется на секреты.
Проверка точной ссылки GHCR не заменяет проверку Cosign и provenance.
Даже добавление второго digest в список не разрешит его смену при текущем
равенстве PodSpec. До реального продвижения нужна отдельная ревизия защиты
полей с тестами на новые поля API, переход на новый digest и возврат.
Нужна также проверка влияния defaulting, webhook и штатных рестартов.
Тесты не доказывают совместимость с будущими релизами.

## HTTPRoute, HPA, PDB — отдельный анализ, без реализации

- HTTPRoute devops-demo может раскрыть /metrics даже при неизменном
  Service. Зафиксировать всю проверенную spec с parent lab-edge/public,
  sectionName http, host app.lab.test, только Exact / и backend
  devops-demo:80. Проверять дополнительные rules, filters, redirects,
  mirrors, backendRefs и отдельные маршруты. Оставить /status Traefik.
- HPA devops-demo. Ограничить scaleTargetRef apps/v1 Deployment devops-demo,
  диапазон 3–6, единственную метрику CPU Utilization 65%, поведение
  scaleDown 60 с. Оставить /status и Deployment /scale. CEL на HPA
  не исключает ручную запись в /scale другими субъектами. Проверить RBAC.
- PDB devops-demo. Закрепить непустой selector name/instance, minAvailable
  целое 2, отсутствие maxUnavailable и согласованное поведение unhealthy.
  Оставить /status и eviction. PDB не гарантирует доступность при всех
  сбоях и не заменяет maxUnavailable Deployment.

## Trivy и разделение ответственности

Две полные выборки по 7 целям gitops, Trivy 0.77.0 с локальным bundle
проверок, без ignore-файлов. Использован существующий scripts/ci/policy.py.

| Модель | KSV-0056 HIGH | MEDIUM | Решение |
|---|---:|---:|---|
| Текущий GitOps, включая новые CEL | 2 | 2 | FAIL, exit 1 |
| Временная копия без patch Service и NetworkPolicy | 0 | 2 | PASS по текущему порогу |

Новые VAP и bindings не дали замечаний. Остались KSV-0048 Deployment
и KSV-0049 ConfigMap. Скрипт сохраняет общий exit 1. Статическое сравнение
не означает смены владельца в Kubernetes. Действующую Role не меняли.
CEL сама по себе не устраняет вывод о правах Role.

Рекомендация: выделить Platform три объекта (один Service и обе NetworkPolicy),
оставить Argo CD пять (Deployment, ConfigMap, HPA, HTTPRoute, PDB).
Platform должна иметь отдельный управляемый процесс и проверяемые разрешения.
Не переносить тот же широкий patch в другую роль ради зелёного скана.
Сохранить один chart и проектировать два непересекающихся набора через
values с неизменными именами и selectors. Перед сменой владельца заморозить
записи, сверить union=8, intersection=0, UID, IP, endpoints, метки, tracking
и NetworkPolicy. В изоляции проверить отключённый prune, снятие старого
tracking с трёх объектов при отзыве прав и безопасное принятие их Platform
без пересоздания. Проверить, что Argo не планирует prune и больше не
пытается patch этих объектов, ServiceMonitor работает, CLI и UI не дают
orphan/conflict. Подготовить обратный переход до работ. Исключение прав
без изменения состава Application чревато отказом sync. Текущая модель
patch-only не восстанавливает удалённые ресурсы. Перенос не проверен runtime.

## План CI и статус

1. После согласования добавить в scan.sh сканирование полного gitops
   и проверенного рендера Foundation с post-render. Сохранять очищенный
   JSON, не выгружать сырые Secret. Обязательны контроль версии/источника
   checks bundle и отказ при ошибке загрузки, неполных или пустых результатах.
2. Проверять наличие обязательных целей, в том числе patch.yaml,
   policies.yaml и bindings.yaml. Порог HIGH/CRITICAL не менять. Пока
   передача сети не доказана, текущий набор обязан блокироваться.
3. На отдельном ephemeral runner выполнять матрицу на одноразовом kind,
   добавив проверку typeChecking, удаления bindings и неизменности fixtures.
   Никакого kubeconfig рабочей среды в CI. Gates и workflows сейчас не менялись.

Локально PASS: Ruff, format, py_compile, bash -n, kubeconform 8/8,
проверки CEL и снятия bindings. Общий статус CONDITIONAL PASS.
Перенос в основной кластер не разрешён. Дальнейшая работа только по согласованию.
