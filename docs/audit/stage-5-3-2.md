# 5.3.2 — GitOps Deployment

**Предварительная проверка восстановлена — 29/29 UP.** Ниже сохранена история блокировок. Миграция не начата.

## Контрольная точка

- PASS. feature/gitops-foundation, HEAD 04b540d. git ls-remote origin refs/heads/main подтвердил e3ad0269234bd1953787cbec58c66d2897d16292, совпадает с origin/main и HEAD^.
- PASS. Отчёты 5.2.2 и 5.2.3 сохранены отдельно без изменения.
- Chart helm/devops-demo уже проверяет формат digest в _helpers.tpl и исключает replicas при включённом HPA. AppProject devops-lab в Git ограничен семью типами в devops-v2, одним репозиторием и локальным кластером.
- До проверки состояния кластера переход заблокирован. Push, merge, изменение прав и ручная синхронизация требуют отдельного согласования. Автоматизация и prune выключены для планируемой миграции.

## Проверки и условия продолжения

- BLOCKED. kubectl с ~/.kube/devops-lab-v2.yaml и context kind-devops-lab-v2 в песочнице получил socket: operation not permitted. Проверка разрешения вне песочницы завершилась по таймауту до запуска команды. Состояние API из этой ошибки определить нельзя.
- NOT TESTED. Argo CD, HPA, Gateway, трафик, 29/29 targets, алерты. До подтверждения доступности не выполнять миграцию.
- NOT TESTED. Инвентаризация UID, ClusterIP, ревизии Helm, образа, HPA. Снять baseline также для внешних Gateway и ServiceMonitor, не включать их в Application.
- NOT TESTED. Повторная проверка подписи и provenance, RBAC, CI, сравнение рендеров и миграция. Предыдущие результаты не заменяют новую проверку.

## Предварительный план отката, не выполнялся

1. Перед передачей зафиксировать ревизию через helm history devops-demo -n devops-v2, сверить helm get manifest и live. Подтвердить наличие исходного локального образа на обоих worker, включая pullPolicy Never. Проверить возможность отката без изменения selectors, ClusterIP и replicas. При любом расхождении остановиться.
2. Установить единственного оператора изменений. При ошибке остановить текущую операцию Argo, убедиться в отсутствии повторной синхронизации, снять только делегированные права записи. Не удалять Application и её ресурсы. Сохранить Helm history.
3. При отдельном согласовании возврата Helm проверить helm rollback devops-demo REV -n devops-v2 --dry-run. Учитывать, что dry-run не гарантирует устранение drift при совпадении ревизий. Сравнить фактические объекты с исходным манифестом. При риске удаления или замены остановиться. Без force, replace, prune и uninstall.
4. Проверить UID, IP сервиса, готовность, HPA, доступность HTTP, targets и алерты. До закрытия инцидента не возобновлять управление из Argo. Операции Helm и Argo не совмещать.
- Узлы NOT TESTED. Повторный запрос на чтение kubectl get nodes также истёк до запуска. Изменён только docs/audit/stage-5-3-2.md. Кластер не изменялся.

## Повтор после переключения на Ask for approval

Оба запроса kubectl get nodes завершились на этапе автоматического согласования до создания процесса. Причина — timeout проверки разрешения. Копирование в Downloads также не было запущено. Требуется рабочий канал ручного подтверждения.

## Последняя проверка после перезапуска сессии

- PASS. Постоянный kubeconfig, kind-devops-lab-v2. Все три узла Ready, Kubernetes v1.37.0. Argo CD 4/4 Ready.
- PASS. Deployment devops-demo 3/3, HPA CPU 1%/65%, диапазон 3–6. Gateway public Programmed=True. Три HTTP 200 через app.lab.test. Service 10.96.164.32. Helm devops-demo revision 4, deployed.
- FAIL. Prometheus 23/29 UP. Два адреса kubelet не совпадают с IP SAN. На 172.18.0.7 сертификат для 172.18.0.2, на 172.18.0.2 для 172.18.0.6. На каждом недоступны /metrics, /metrics/cadvisor и /metrics/probes. Активных алертов нет.
- STOP. До восстановления TLS и 29/29 UP дальнейшие проверки и миграция приостановлены. CSR не одобрялись. Отдельно согласовать проверку и адресное одобрение актуальных kubelet-serving CSR. UID, образ и полную конфигурацию HPA снять после восстановления. Подпись, provenance, RBAC и сравнение рендеров на этом этапе ещё не проверены. Кластер и права не менялись.

## Адресное восстановление TLS

Одобрены только новейшие csr-h475f для devops-lab-v2-control-plane (172.18.0.7) и csr-rwqn4 для devops-lab-v2-worker (172.18.0.2). Сверены Docker cluster label, IP сети kind, Ready и InternalIP. Проверены подпись EC, signer kubernetes.io/kubelet-serving, username и CN system:node:<имя>, O system:nodes, группы nodes/authenticated, единственное расширение SAN с точными DNS и IP, digital signature и server auth. PUT approval содержал исходные UID и resourceVersion. Восемь других CSR не изменялись.

**Восстановление PASS.** Оба запроса Approved,Issued. Prometheus 29/29 UP и 0 alerts, top nodes 3/3 (201/114/83m), top pods 3/3 (1m, 64/70/62 Mi), HPA 1%/65%, HTTP 3/3. На обоих workers образ 2.0.0-obs имеет ID 8caf84a38a557. Tracking annotation, cluster.inClusterEnabled=false.

### Снимок до передачи, Helm revision 4

~~~text
devops-v2 Deployment devops-demo eb04cfaa-9695-4207-89ff-8f6e792d3ecd
devops-lab-v2-app:2.0.0-obs
devops-v2 Service devops-demo 577ff98f-186e-4de1-8ca6-c3e105d31788
10.96.164.32
devops-v2 ConfigMap devops-demo-config 9f515458-fee4-4ee5-9bef-07afa76987fb
devops-v2 HorizontalPodAutoscaler devops-demo 45b0f665-0b5a-4b20-b3ba-6091b500a8cb
{"behavior": {"scaleDown": {"policies": [{"periodSeconds": 15, "type": "Percent", "value": 100}], "selectPolicy": "Max", "stabilizationWindowSeconds": 60}, "scaleUp": {"policies": [{"periodSeconds": 15, "type": "Pods", "value": 4}, {"periodSeconds": 15, "type": "Percent", "value": 100}], "selectPolicy": "Max", "stabilizationWindowSeconds": 0}}, "maxReplicas": 6, "metrics": [{"resource": {"name": "cpu", "target": {"averageUtilization": 65, "type": "Utilization"}}, "type": "Resource"}], "minReplicas": 3, "scaleTargetRef": {"apiVersion": "apps/v1", "kind": "Deployment", "name": "devops-demo"}}
devops-v2 PodDisruptionBudget devops-demo d49afc3f-2ddd-4611-8634-48aa2b780411
devops-v2 NetworkPolicy devops-demo-deny 2980cc58-2796-403d-8e56-4595beea1f82
devops-v2 NetworkPolicy devops-demo-http 3b2b7638-8322-4444-b3a7-ab23ca045e61
devops-v2 HTTPRoute devops-demo 031b222e-3b5c-4d54-973f-45252e6fad23
lab-edge Gateway public b83fd668-0642-485a-981e-ddadf0d6214e
monitoring ServiceMonitor devops-demo 74de4c06-aeb7-439c-840f-2d1e91256e74
~~~

## Подготовка без применения

- PASS. Проверен опубликованный commit e3ad0269234bd1953787cbec58c66d2897d16292. Chart совпадает с локальным. scripts/ci/verify-image.sh подтвердил digest, сертификат workflow ci.yml@refs/heads/main, issuer GitHub Actions и inclusion в transparency log. gh attestation verify проверил тот же digest, repository DKucheryavykh/devops-k8s-lab, source digest e3ad026…, source ref refs/heads/main и signer workflow. Бинарники по scripts/ci/release.lock.
- PASS. В gitops/devops-v2/application.yaml оставлены тот же releaseName и chart. valuesObject передаёт digest и IfNotPresent. Chart уже валидирует digest, и при HPA не задаёт replicas. RespectIgnoreDifferences и игнорирование только /spec/replicas данного Deployment. FailOnSharedResource. Нет автоматизации, prune и каскадного финализатора.
- PASS. Сравнены helm get manifest, локальный helm template, встроенный helm template repo-server из проверенного Git SHA, live и kubectl apply --dry-run=server. Восемь объектов. У всех совпали UID до и после моделирования, labels, data и spec кроме image и imagePullPolicy. Сохранены selectors, ClusterIP, HPA, PDB, обе NetworkPolicy, HTTPRoute. Ожидаются новые технические аннотации last-applied (kubectl предупредил об отсутствии у всех восьми) и tracking-id. Предыдущего tracking-id нет. Внешние Gateway и ServiceMonitor не входят в Application, проверены listener, namespace, метки и порт.
- PASS. Установленный AppProject совпадает с ограничениями в Git. Сервер принял dry-run Application и обе пары Role/RoleBinding. Текущий controller может читать Application, не может patch Deployment, get Secrets, delete Service и create Deployment. Подготовленные правила проверены статически на get/patch восьми объектов и запреты для посторонних имён, удаления, создания и Secret. В devops-v2 чтение типов на уровне namespace требуется для list/watch. Права patch только по именам. Полномочия на patch Deployment чувствительны, даже без прямого get Secret.
- PASS только симуляция. helm rollback devops-demo 4 -n devops-v2 --dry-run успешен. Фактический откат не запускался. Helm может считать историю неизменной после стороннего patch. До возврата при необходимости восстановить точный образ и Never по manifest revision 4 через проверенный адресный patch с precondition UID и resourceVersion после отдельного разрешения. Не применять старый manifest целиком без diff.
- NOT TESTED. Фактический рендер через Application, live RBAC после выдачи, sync и все испытания во время и после миграции. Локальная цель пока выключена. Реальное поведение кэша Argo при ограниченных list/watch и patch-only требует проверки до sync.

## Решение до публикации

PASS локально. scripts/ci/validate.sh завершился с кодом 0. Ruff lint/format 16 файлов, pytest 13 passed за 2.03 s, coverage 92.42%, Compose config, Helm lint/template (рекомендация icon), kubeconform 47/47, семь правил и тесты promtool, actionlint. Отдельно scripts/ci/schema.sh gitops/devops-v2/*.yaml — 5/5 valid, 0 skipped. git diff --check и проверка новых файлов пройдены. В чистом venv не было PySocks. Вместо загрузки pip использован локальный кэш 17 wheels с проверкой --require-hashes. Таймауты согласования отдельных запусков не учитывались как результаты тестов.

Предлагаемый состав коммита — docs/audit/stage-5-3-2.md и gitops/devops-v2/{README.md,application.yaml,read.yaml,patch.yaml}. Отчёты 5.2.2 и 5.2.3 исключить. Ранее принятый commit 04b540d также входит в ветку.

1. Только с разрешения — commit, push feature/gitops-foundation и PR в main. Ожидать удалённого CI. Перед merge повторно сверить SHA, main-protection и обязательный validate. Публикация из main может создать другой digest, не менять согласованный образ автоматически.
2. Только после отдельного разрешения — merge. Сверить опубликованную конфигурацию с локальной. До изменения кластера получить отдельное разрешение. Не использовать локальную ветку в Application.
3. Проверить свежий baseline и заморозить Helm writers. Ограниченная регистрация цели и read-only сравнение через Application до выдачи patch. При любом неожиданном diff, отказе RBAC или деградации остановиться. Не применять весь каталог сразу.
4. При допуске начать HTTP-сэмплирование до выдачи patch, сверить can-i, выполнить один manual sync. Проверить Synced/Healthy, imageID, UID, HPA, сеть, 29 targets, Grafana и Loki. Зафиксировать продолжительность, ошибки и p50/p95/p99. Ни одного из этих действий в рамках подготовки не выполняли.

Итог — восстановление и локальная подготовка PASS. Удалённый CI, фактическое управление и миграция NOT TESTED. Ожидается разрешение. 5.3.3 не начат.
