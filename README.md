# DevOps Kubernetes Lab

Практический DevOps-проект, демонстрирующий полный цикл контейнеризации, оркестрации, мониторинга и CI/CD для небольшого веб-приложения.

## Architecture

```text
Developer
    |
    v
  GitHub
    |
    v
GitHub Actions
    |
    +--> Python validation
    +--> Docker Compose validation
    +--> Helm lint / template
    +--> Docker Buildx
              |
              v
             GHCR

Local build + Helm
              |
              v
        Kubernetes (kind)
              |
              v
         Traefik Gateway API
              |
              v
        Kubernetes Service
              |
              v
      Flask / Gunicorn Pods
              |
              v
          /metrics
              |
              v
        ServiceMonitor (stage 4)
              |
              v
          Prometheus
```

## Technology Stack

- Python 3.12
- Flask
- Gunicorn
- Docker
- Docker Compose
- Nginx
- HAProxy
- Kubernetes
- kind
- Traefik Gateway API
- Helm
- Prometheus Operator, Alertmanager, Grafana
- Loki and Grafana Alloy
- ServiceMonitor
- GitHub Actions
- GitHub Container Registry (GHCR)

## Application

Приложение предоставляет несколько HTTP endpoints:

- `/` — информация о приложении и окружении
- `/health` — liveness endpoint
- `/ready` — readiness endpoint
- `/metrics` — метрики в формате Prometheus

Пример ответа:

```json
{
  "environment": "kubernetes",
  "hostname": "devops-demo-example",
  "message": "Running from Helm",
  "service": "devops-k8s-lab"
}
```

## Docker

Сборка Docker-образа:

```bash
docker build -t devops-k8s-lab .
```

Запуск контейнера:

```bash
docker run --rm -p 127.0.0.1:8080:8080 devops-k8s-lab
```

Приложение запускается через Gunicorn от непривилегированного пользователя.

Docker-образ содержит `HEALTHCHECK`, использующий endpoint `/health`.

## Docker Compose

Nginx OSS и HAProxy независимо балансируют HTTP между тремя контейнерами
Flask/Gunicorn. У каждого backend два worker. Все контейнеры приложения
подключены только к внутренней сети backend. На хост опубликованы два
loopback-порта прокси. Для запуска нужен современный Docker Compose с
поддержкой start_interval и --wait (проверено на 5.8.1).

```text
127.0.0.1:8088 → Nginx   ─┐                ┌─ app-1:8080
                          ├─ Docker DNS ───┼─ app-2:8080
127.0.0.1:8090 → HAProxy ─┘   app:8080     └─ app-3:8080
```

Перед запуском убедитесь, что порты свободны. Для другого проекта задайте
уникальное имя и пару свободных портов через NGINX_PORT и HAPROXY_PORT.

```bash
export COMPOSE_PROJECT_NAME=devops-demo
docker compose config -q
docker compose up -d --build --wait
docker compose ps
curl -fsS http://127.0.0.1:8088/
curl -fsS http://127.0.0.1:8090/
```

Масштабирование без перезапуска прокси (от 1 до 16 реплик в этом профиле).
При обычном запуске без --scale Compose возвращает конфигурацию к трём репликам.

```bash
docker compose up -d --no-build --pull never --scale app=5 --wait app
docker compose up -d --no-build --pull never --scale app=3 --wait app
```

HAProxy Stats слушает только 127.0.0.1:8404 **внутри контейнера HAProxy**.
Порт не публикуется. Секрет не требуется. Просмотр доступен оператору с
правами Docker exec. Запрос к /stats на порту приложения не открывает статистику.

```bash
docker compose exec -T haproxy wget -qO- 'http://127.0.0.1:8404/stats;csv'
docker compose logs --tail 20 nginx haproxy
docker compose down --timeout 30
```

Проверка с отдельным случайным project name и динамическими локальными
портами запускает собственный стек и удаляет его контейнеры и сети в конце.
Она выполняет реальные остановки и пересоздание только своего backend.

```bash
python3 -u scripts/compose_audit.py
```

Подробности — [сценарии и результаты этапа 2](docs/audit/stage-2.md).
Здоровье самих прокси проверяют /nginx-health и /haproxy-health.
Для доступности приложения проверяйте /ready или / через каждый вход.
Оба прокси и все реплики работают на одном Docker-хосте.

## Kubernetes и Helm

Изолированный kind-кластер `devops-lab-v2` использует Kubernetes 1.37,
один control-plane и два worker. Единственный источник манифестов приложения
находится в `helm/devops-demo`. В `kubernetes/` находятся namespace, edge и RBAC.
Два Traefik обслуживают Gateway API Standard. Путь запроса проходит через
127.0.0.1:18081, NodePort 30080, listener 8000 и HTTPRoute с точным путём /.
Backend указан как ClusterIP Service. Доступ к /metrics через маршрут закрыт.

### Новый кластер

Потребуются Linux amd64, Docker с поддержкой save --platform, kind 0.33,
kubectl 1.38, Helm 3, Python 3.12 с PyYAML и cryptography, curl, openssl.
Проверьте свободный порт и запас inotify. При необходимости задайте LAB_PROXY
для загрузки YAML и получения Traefik через Registry API. Docker использует
свой сетевой доступ. Для кэшированной amd64-копии kindest/node v1.37.0
можно задать LAB_NODE_CACHE с локальным именем образа. Скрипт сверяет
его ID и проверяет digest кэшированных образов компонентов. Скрипт прерывается
при существующем кластере или файле конфигурации. Не удаляйте действующий
кластер для запуска проверок.

```bash
export KUBECONFIG="$(mktemp -d)/config"
bash scripts/k8s/bootstrap.sh
```

### Изолированная приёмка

Для отдельной проверки из корня проекта используйте чистую подоболочку.
Порт 18082, имя кластера и тег 2.0.0-acceptance зарезервированы для неё.
Перед запуском убедитесь, что эти ресурсы свободны. Сначала проверьте
`kind get clusters`, `docker image ls`, `ss -ltn`, `free -h` и
`cat /proc/sys/fs/inotify/max_user_instances`. На стенде с тремя
кластерами использовался лимит 512. Скрипт его не меняет.

```bash
(
  set -e
  export LAB_CLUSTER=devops-lab-v2-acceptance
  export KUBECONFIG="$(mktemp -d)/config"
  bash scripts/k8s/bootstrap.sh
  kubectl get nodes
  kubectl -n lab-edge get gateway,pods -o wide
  kubectl top nodes
  curl --noproxy '*' -fsS -H 'Host: app.lab.test' http://127.0.0.1:18082/
  python3 -u scripts/k8s/verify.py liveness
)
```

При холодном старте для первого ответа top может потребоваться интервал
сбора метрик. Сценарий liveness блокирует Gunicorn workers одной реплики
на срок до 85 с. Он проверяет событие kubelet, смену контейнера без смены
UID Pod и возврат в трафик. Сценарий доступен только в кластере приёмки.
Bootstrap оставляет ресурсы для диагностики и отклоняет повторную установку
поверх существующего кластера. Для очистки только своего временного кластера
снова задайте отдельный KUBECONFIG и выполните
`kind delete cluster --name devops-lab-v2-acceptance`. Удаляйте локальный
тег приёмки и временные каталоги только если их создал этот запуск.

### Управление через GitOps

В devops-lab-v2 приложение управляется Argo CD. Проверка текущего
состояния — `bash gitops/argocd/check.sh`. См. [Foundation](gitops/argocd/README.md)
и [процедуру передачи и аварийного возврата](gitops/devops-v2/README.md).
Не обновляйте devops-demo через Helm. Bootstrap применим только к новому кластеру.

### Существующий кластер и испытания

```bash
export KUBECONFIG="$HOME/.kube/devops-lab-v2.yaml"
test -s "$KUBECONFIG" || exit 1
kubectl -n devops-v2 get pods,hpa,pdb
curl --noproxy '*' -H 'Host: app.lab.test' http://127.0.0.1:18081/
python3 -u scripts/k8s/verify.py security policy gateway
```

Запускайте проверки только в выделенной лаборатории без постороннего
трафика. Имена сценариев можно передавать по одному. Сценарии deletion, readiness,
liveness, rollout и drain доступны только в новом devops-lab-v2-acceptance
без Argo CD при подтверждённом владельце Helm. Тесты создают
временных клиентов, удаляют одну реплику, меняют готовность, выполняют
upgrade/rollback Helm, drain/uncordon и нагружают приложение. Перед drain
проверьте, что на worker нет сторонних нагрузок или важных emptyDir.
При прерывании проверьте cordon, /tmp/unready и helm history.
Проверка gateway сопоставляет точные дельты counter и histogram с hostname.
Задержки измеряются клиентом через новые HTTP-соединения.

PSS Restricted, default-deny и проверяемая Kindnet изоляция дополняют
защиту контейнеров. Monitoring разрешён только Pod с меткой
`app.kubernetes.io/name=prometheus` в namespace monitoring. Политики
ограничивают порт, доступ к путям внутри этого порта зависит от приложения.
HPA поддерживает 3–6 реплик по CPU, PDB допускает одно добровольное
вытеснение из трёх. Для Traefik и приложения используется maxSkew 1 с ScheduleAnyway.
При drain можно сохранить число реплик на одном worker, но после uncordon
они могут остаться вместе. Строгое требование разных узлов сохранило бы
разделение ценой Pending при недоступности worker. Для двух Ready Traefik
на одном узле сценарий rebalance_edge запрашивает одно вытеснение через PDB
и проверяет фактическое размещение.
Все узлы делят хост WSL. Сертификаты Metrics Server лабораторные,
срок leaf 365 дней. Для новых serving CSR используйте процедуру восстановления ниже.
Результаты и ограничения приведены в [отчёте](docs/audit/stage-3.md).

## Container Registry

Целевой registry — `ghcr.io/dkucheryavykh/devops-k8s-lab`. Тег сборки
содержит полный Git SHA. Workflow не публикует latest. По умолчанию
приложение в kind остаётся на локальном образе с Never. Для внешнего
registry Helm требует image.digest. Манифесты из GHCR на данном этапе
автоматически не применяются.

### Угрозы и границы доверия

- Недоверенный PR может изменить Dockerfile и выполнить код. Проверки
  выполняются на отдельном GitHub-hosted runner с contents read без
  registry credentials и OIDC. Используется pull_request. Для main
  нужна защита ветки и обязательное ревью workflow, скриптов и lock-файлов.
- При подмене исполняемых файлов проверяются SHA-256 инструментов и
  хеши Python wheels. Actions закреплены по полным SHA. Gitleaks проверяет
  историю доступных refs и HEAD, включая merge PR, затем рабочее дерево.
  Диагностика находок подавлена. Для расследования используйте локально
  `gitleaks git --redact=100 --log-opts="--all HEAD" .` и ротируйте утечки.
- Образ linux/amd64 собирается один раз. Smoke и Trivy используют один
  OCI-архив. Проверяются digest и размеры манифеста, конфигурации и слоёв.
  В publish передаются архив и отдельно digest через needs. Повторной
  сборки нет. До и после копирования regctl сверяет digest.
- Доверие к источнику требует проверки подписи и provenance. Публикация
  и подпись не атомарны. Если подпись не удалась, не используйте образ.
  Для закрытых репозиториев проверьте доступность GitHub attestations
  и допустимость публикации сведений о подписи в публичном журнале
  Sigstore. Перед первым запуском убедитесь, что пакет GHCR доступен
  GITHUB_TOKEN репозитория, включая чтение манифестов и создание пакета.

### Политика блокировки

Любая находка Gitleaks или pip-audit блокирует CI. Для Dockerfile и
Kubernetes блокируются HIGH и CRITICAL. Для CVE Trivy блокируются все
CRITICAL и HIGH с доступной исправленной версией. HIGH без исправления
остаются в полном отчёте. Для локальной лаборатории они требуют ручного
анализа применимости перед продвижением, поскольку обновить пакет пока
нельзя. При появлении исправления проверка станет блокирующей.
MEDIUM, LOW и UNKNOWN также сохраняются. Это политика лаборатории,
для production нужен отдельный анализ риска. Ошибки сканеров, загрузки
базы, возраст базы более 48 часов и отсутствие ожидаемых результатов
прерывают проверку. Проверяйте повторно после обновления базы.

### Проверка образа и выпуск

После установки release-инструментов из корня проекта подставьте
доверенные значения digest и полного commit SHA. Для закрытого пакета
нужны права чтения. Не выводите токены в терминал.

```bash
tools=$(mktemp -d)
bash scripts/ci/tools.sh "$tools" scripts/ci/release.lock
export PATH="$tools:$PATH"
image=ghcr.io/dkucheryavykh/devops-k8s-lab
repo=DKucheryavykh/devops-k8s-lab
: "${digest:?set expected sha256 digest}" "${sha:?set expected Git SHA}"
bash scripts/ci/verify-image.sh "$digest"
gh attestation verify "oci://$image@$digest" --repo "$repo" \
  --source-digest "$sha" --source-ref refs/heads/main \
  --signer-workflow "$repo/.github/workflows/ci.yml"
helm template devops-demo helm/devops-demo -n devops-v2 \
  --set-string image.repository="$image" --set-string image.digest="$digest" \
  --set image.pullPolicy=IfNotPresent
```

Cosign требует issuer `https://token.actions.githubusercontent.com`
и identity `https://github.com/DKucheryavykh/devops-k8s-lab/.github/workflows/ci.yml@refs/heads/main`.
Сверяйте metadata.component.hashes в sbom.cdx.json с digest манифеста.
SBOM сохраняется в CI, отдельной подписи SBOM нет.
Для выпуска из текущего main после успешного publish выберите Run workflow
с версией вида v1.2.3. Job release проверит подпись и provenance, присвоит
новый тег тому же digest и проверит его. Существующая версия отклоняется.
Для отката выберите проверенный прежний digest. При повторе только publish
архив выбирается по ID из успешного validate. Если архив уже истёк,
повторите весь workflow. Для первого выпуска допустим только ответ
404 на запрос отсутствующего манифеста. Сетевые ошибки и отказ в доступе
останавливают публикацию. При другом digest
того же SHA не перезаписывайте тег.

## Observability

Только для действующего `devops-lab-v2` из этапа 3. Нужны Python 3.12,
Linux amd64, Helm 3, kind, Docker, kubectl, curl и openssl. Проверьте
ресурсы WSL, доступ к реестрам и наличие StorageClass standard. При
необходимости задайте LAB_PROXY в окружении текущей оболочки. Не сохраняйте
его значение в репозитории. Запуск из корня проекта:

```bash
export KUBECONFIG="$HOME/.kube/devops-lab-v2.yaml"
test -s "$KUBECONFIG" || exit 1
kubectl get nodes
kubectl top nodes
bash monitoring/scripts/install.sh
```

Установщик обновляет Traefik и компоненты мониторинга, не меняя релиз
приложения. Для тестовых клиентов policies нужен локальный образ
`2.0.0-local` из bootstrap на workers. Установщик проверяет digest
компонентов из monitoring/images.lock и запускает monitoring/scripts/stack.sh.
Последний можно запускать отдельно для повторного применения Helm values,
JSON дашбордов, ServiceMonitor, правил и манифестов с уже загруженными
образами. При изменении кода используйте новый тег и обновите ссылки на него.
Изменения файлов конфигурации Loki и Alloy требуют перезапуска соответствующего
Deployment. Не перезапускайте их одновременно без необходимости.

| Компонент | Назначение |
|---|---|
| kube-prometheus-stack 96.9.1 | Operator, Prometheus, Alertmanager, Grafana, node-exporter, kube-state-metrics |
| Metrics Server | CPU для существующего HPA, без второго экземпляра |
| Loki 3.7.11 | Одиночный процесс, TSDB v13, файловое хранилище на PVC |
| Alloy v1.23.0 | Чтение pods/log через API в devops-v2 и lab-edge, фильтрация HTTP-событий |
| lab-receiver | Локальный HTTP-получатель уведомлений, без внешних интеграций |

Все интерфейсы доступны через ClusterIP. Для локального доступа откройте
нужный туннель в отдельном терминале с выделенным KUBECONFIG:

```bash
kubectl -n monitoring port-forward --address 127.0.0.1 svc/monitoring-grafana 3000:80
kubectl -n monitoring port-forward --address 127.0.0.1 svc/lab-prometheus 9090:9090
kubectl -n monitoring port-forward --address 127.0.0.1 svc/lab-alertmanager 9093:9093
kubectl -n monitoring port-forward --address 127.0.0.1 svc/loki 3100:3100
```

Учётная запись Grafana admin использует автоматически созданный Secret
`monitoring/lab-grafana-admin`, ключ `admin-password`. Не включайте его
в отчёты и вывод CI. Для автоматической проверки скрипт читает его в память.
В папке Lab автоматически появляются Kubernetes Overview, Application
Reliability, Gateway & Traefik, HPA & Autoscaling и Centralized Logging.
Дашборды хранятся в `monitoring/dashboards/`, обе datasource в values.yaml.
Фильтры namespace и pod применяются к рядам соответствующей детализации.
Для панелей latency нужен трафик в последние 5 минут. Пример поиска в Loki:

```logql
{job="lab-http", namespace="devops-v2"} | json | status="404" | severity="warn"
```

Проверка состояния не меняет кластер. Для прямых запросов используются
краткоживущие туннели только на loopback:

```bash
python3 -u monitoring/scripts/check.py status
```

Остальные сценарии запускайте по одному в согласованное окно, без посторонних
запросов. Используйте `python3 -u monitoring/scripts/check.py ИМЯ`.

| Имя | Действие |
|---|---|
| metrics | 120 GET / через Gateway, точные дельты, квантили по бакетам |
| policies | Два временных клиента, allow/deny для приложения и Traefik |
| logs | Тестовые HTTP 200 и 404, проверка фильтрации в Loki |
| dashboards | Сверка JSON через Grafana API и запросов в обоих источниках после сбора данных |
| alert | Заблокирован для защиты готовности приложения |
| scale | Заблокирован для защиты управляемого HPA |
| persist | Удаляет один Pod Prometheus. Во время восстановления есть перерыв в сборе метрик |

После прерывания проверьте отсутствие `/tmp/unready` на репликах приложения,
minReplicas=3 и состояние Prometheus. Не удаляйте PVC при перезапуске.
Хранение local-path привязывает данные к узлу kind. Удаление кластера
может уничтожить историю. Подробности, ограничения и результаты приведены
в [отчёте этапа 4](docs/audit/stage-4.md).

### Восстановление после перезапуска WSL

Запускайте из корня проекта после старта Docker. Если отдельный kubeconfig
отсутствует, сначала проверьте `kind get clusters` и наличие devops-lab-v2.
Только для первого создания файла выполните в отдельной оболочке
`(umask 077 && mkdir -p "$HOME/.kube" && set -C && kind get kubeconfig --name devops-lab-v2 > "$HOME/.kube/devops-lab-v2.yaml")`.
Не перезаписывайте существующий файл без проверки адреса API.

```bash
export KUBECONFIG="$HOME/.kube/devops-lab-v2.yaml"
docker ps -a --filter label=io.x-k8s.kind.cluster=devops-lab-v2
cat /proc/sys/fs/inotify/max_user_instances
timeout -k 10 540 python3 -Bu monitoring/scripts/recover.py --wait 360
python3 -Bu monitoring/scripts/verify_panels.py
```

Ожидаются три работающих контейнера узлов и PASS v2. При меньшем лимите
inotify, чем проверенные 512, проверьте логи kube-proxy на fsnotify.
Скрипт не меняет sysctl. По умолчанию он проверяет состояние, создаёт
локальные туннели и отправляет три GET / за проход. Бюджет повторов включает
preflight. Внешний timeout ограничивает и последнюю попытку.

При Pending обычная проверка останавливается до health. Сначала изучите
`kubectl --context kind-devops-lab-v2 get csr`. Нужны cryptography и PyYAML
(версии Linux amd64 для тестов в requirements-ci.txt). Старый режим
`--approve-serving` требует проверки всей группы, может записать несколько
одобрений и не подходит для выборочного восстановления. При накопленных
запросах не запускайте его или scripts/k8s/metrics.py напрямую.

#### Один устаревший serving SAN в devops-lab-v2

Работайте с доверенного хоста, в одном закрытом сеансе без параллельных
операторов одобрения. Проверьте время хоста и API, контекст, endpoint,
TLS и доступ к Docker. Сверьте Node UID, имя, ID контейнера, InternalIP,
label кластера и IP сети kind с инвентарём. Все три узла должны быть Ready.
Проверьте, что сертификат на 10250 имеет тот же отпечаток, что и локальный
serving-сертификат узла. Не доверяйте произвольному Docker context, общей
учётной записи kubelet или неизвестному CA.

Сначала дождитесь штатной повторной попытки без перезапуска. В двух
терминалах наблюдайте за `kubectl --context kind-devops-lab-v2 get csr -w`
и `docker exec devops-lab-v2-worker journalctl -fu kubelet -o short-iso-precise`.
Для каждого окна наблюдения создавайте новый файл до появления запроса.
Файл доверенный, не редактировать и не брать из чужих каталогов.

```bash
export KUBECONFIG="$HOME/.kube/devops-lab-v2.yaml"
node=devops-lab-v2-worker
umask 077
work=$(mktemp -d)
python3 -Bu monitoring/scripts/recover.py --node "$node" --snapshot "$work/before.json"
```

Снимок сохраняет только локальные данные проверки и имена с UID всех CSR.
Окно 180 секунд ограничивает риск работы с уже брошенным запросом. При
истечении окна без события подготовьте новое до следующей попытки.
Запрос в ту же секунду, что и снимок, может быть отклонён из-за точности
часов. Не менять время в файле. Не выбирать самый новый из старых CSR.

После единственного нового события kubelet-serving этого узла задайте
`csr` равным точному имени из watch. Диагностика без записи в кластер:

```bash
kubectl --context kind-devops-lab-v2 describe csr "$csr"
kubectl --context kind-devops-lab-v2 get csr "$csr" -o jsonpath='{.spec.request}' |
  base64 -d | openssl req -noout -verify -text
python3 -Bu monitoring/scripts/recover.py --node "$node" --baseline "$work/before.json" --csr "$csr"
```

Сверьте события с журналом именно работающего kubelet, включая InvocationID,
отсутствие таймаута, смены процесса, конкурирующего запроса или выдачи.
Проверьте подпись, requester и CN system:node:<имя>, группу и O system:nodes,
signer kubernetes.io/kubelet-serving, единственные DNS и IP в SAN и назначения
digital signature и server auth. Отдельно подтвердите привязку к клиенту.
Скрипт сопоставляет [идентификатор X.509 от API](https://github.com/kubernetes/kubernetes/blob/master/staging/src/k8s.io/apiserver/pkg/authentication/request/x509/x509.go)
в spec.extra.authentication.kubernetes.io/credential-id с X509SHA256 от DER
публичного kubelet-client-current.pem доверенного контейнера. Закрытый ключ
не извлекается. Это удостоверяет учётные данные отправителя при доверии
к API и исключительном владении клиентским ключом. Подпись PKCS#10 сама
по себе не доказывает, что процесс продолжает удерживать serving-ключ.
При отсутствии атрибута, локального сертификата, корреляции событий,
при подозрении на утечку или любой неоднозначности остановитесь.

Только после отдельного разрешения на запись и ручной сверки сохраните
полный SHA256 из Reviewed в переменную `review`. Не вычисляйте его повторно
для обхода ошибки. Следующая команда выполняет одно одобрение:

```bash
python3 -Bu monitoring/scripts/recover.py --node "$node" --baseline "$work/before.json" \
  --csr "$csr" --approve-reviewed "$review"
```

Снимок, UID, resourceVersion и содержимое CSR связаны хешем. Проверка
запрашивает данные повторно перед PUT /approval. При конфликте или потере
ответа повторно не отправлять. Прочитайте состояние CSR и узла. Операции
чтения Node, списка CSR и PUT одного CSR не образуют общую транзакцию.
Старые запросы и запросы других узлов остаются без изменений.

После выдачи сравните SPKI CSR, выданного сертификата и действующего
сертификата kubelet. Проверьте цепочку CA, IP SAN и живой TLS через
`openssl s_client -connect "$ip:10250" -verify_ip "$ip" -verify_return_error -CAfile "$ca"`
из доверенной сети с проверенными IP и CA. Через API Prometheus проверьте
29/29 UP без lastError и два последовательных обновления lastScrape каждой
цели. Проверьте Ready 3/3 узлов и реплик, HPA, Argo CD Synced/Healthy,
Prune off, HTTP 200 через 127.0.0.1:18081 с Host app.lab.test и отсутствие
посторонних изменений UID, spec и PVC. Обычный recover.py продолжит
останавливаться при других Pending. Не одобрять их ради PASS.

#### Если kubelet перестал повторять запросы

Перезапуск не входит в скрипт. Только после отдельного согласования окна
обслуживания для worker и подтверждения отсутствия активного запроса.
Возможны краткая потеря Ready, метрик и управления Pod, а при длительной
остановке — вытеснения. Сохраните снимок узлов, workload, PDB, PVC, CSR,
отпечатков и InvocationID. При деградации других узлов, приложения, PDB
или API остановитесь. Оставьте watch и журнал включёнными.

1. Ещё раз сверить ID контейнера и адрес. Только для указанного worker
   однократно выполнить `docker exec devops-lab-v2-worker systemctl restart kubelet`.
2. Проверить `docker exec devops-lab-v2-worker systemctl is-active kubelet`,
   новый InvocationID через `systemctl show -p InvocationID --value kubelet`
   внутри контейнера и `kubectl --context kind-devops-lab-v2 wait --for=condition=Ready node/devops-lab-v2-worker --timeout=60s`.
   Убедиться в возобновлении renewal Lease узла и прежних UID, IP, клиентском
   сертификате и ID контейнера.
3. Снимок до restart недействителен. Начать новое окно после стабилизации.
   Если первый запрос уже появился, пропустить его и наблюдать за следующей
   штатной попыткой. При таймауте Ready, повторном restart, пропуске событий,
   неожиданной смене идентичности или отсутствии новой попытки за 20 минут
   остановиться и сохранить журнал. Не перезапускать повторно, не удалять
   CSR, ключи, PVC и не пересоздавать кластер.

[Разбор инцидента](docs/audit/stage-4-recovery.md) и
[итоговая сверка Grafana и HPA](docs/audit/stage-4-final.md).

## CI/CD

```text
PR → main / push → main или feature/devops-lab-v2
  └─ validate (35 мин, contents read)
       ├─ Gitleaks → pip check → Ruff → pytest + branch coverage ≥ 90%
       ├─ Compose → Helm → Kubeconform с CRD
       ├─ Promtool → Actionlint → pip-audit → Buildx → smoke → Trivy → SBOM
       └─ только успешный push в main исходного репозитория
            └─ publish (15 мин) → GHCR → Cosign OIDC → provenance
```

Запуск из корня на Linux x86_64 с CPython 3.12, Docker Compose и Buildx.
Понадобится доступ к PyPI, GitHub, get.helm.sh и raw.githubusercontent.com.
При SOCKS5 установите PySocks в созданный venv до обращения pip к сети.

```bash
ci_dir=$(mktemp -d)
python3 -m venv "$ci_dir/venv"
source "$ci_dir/venv/bin/activate"
python -m pip install --require-hashes -r requirements-ci.txt
bash scripts/ci/tools.sh "$ci_dir/tools"
export PATH="$ci_dir/tools:$PATH"
bash scripts/ci/validate.sh
bash scripts/ci/tools.sh "$ci_dir/tools" scripts/ci/security.lock
bash scripts/ci/secrets.sh
python -m venv "$ci_dir/audit"
"$ci_dir/audit/bin/pip" install --require-hashes -r scripts/ci/audit.txt
PATH="$ci_dir/audit/bin:$PATH" bash scripts/ci/audit.sh "$ci_dir/reports/deps"
docker buildx build --no-cache --platform linux/amd64 --provenance=false --sbom=false \
  -t "lab-ci:$(git rev-parse HEAD)" --output "type=oci,dest=$ci_dir/image.tar" .
bash scripts/ci/smoke.sh "$ci_dir/image.tar" "$ci_dir/work"
bash scripts/ci/scan.sh "$ci_dir/work/layout" "$ci_dir/reports"
```

Для SOCKS5 установите PySocks также в audit-venv из проверенного wheel.
Buildx должен поддерживать экспорт OCI, Docker — его загрузку. При ошибке
остановитесь. В CI обёртки Buildx отключены для SBOM и provenance,
поскольку CycloneDX формируется Trivy по итоговому образу, а происхождение
подтверждает actions/attest для проверенного digest. Сроки хранения
security-отчётов и архива main составляют 14 дней и 1 день соответственно.
[Результаты DevSecOps](docs/audit/stage-5-2.md).

Отчёт coverage выводится в терминал и GitHub Step Summary. Измеряется код
Flask. Тесты Gunicorn и восстановления входят в pytest. При ошибке любой
проверки публикация блокируется. Для форматирования выполните
`ruff format app tests scripts monitoring/scripts`. Проверка схем охватывает
рендер приложения, kubernetes/*.yaml и манифесты monitoring. Helm values
и kind-config не являются объектами Kubernetes. Проверка схем не заменяет
admission на сервере. Для изолированной проверки правил используйте
`bash scripts/ci/rules.sh`. Ожидания находятся в tests/prometheus.

Все Actions закреплены по SHA. Dependabot проверяет версии еженедельно.
При обновлении Python-зависимостей перепроверьте хеши wheels для Linux amd64.
Для обновления CLI сверяйте версии и контрольные суммы scripts/ci/tools.lock
с релизами разработчиков. Для схем обновляйте ревизии в scripts/ci/schema.sh.
[Матрица локальных проверок](docs/audit/stage-5-1.md).

## Repository Structure

```text
devops-k8s-lab/
├── .github/
│   └── workflows/
│       └── ci.yml
├── app/
│   ├── app.py
│   └── requirements.txt
├── haproxy/
│   └── haproxy.cfg
├── helm/
│   └── devops-demo/
├── kubernetes/
├── monitoring/
│   ├── dashboards/
│   ├── scripts/
│   ├── values.yaml
│   └── servicemonitor.yaml
├── nginx/
│   └── nginx.conf
├── Dockerfile
├── docker-compose.yml
├── kind-config.yaml
└── README.md
```

## What This Project Demonstrates

Проект демонстрирует практическую работу с Docker, reverse proxy, Kubernetes, Helm, Gateway API, health/readiness probes, rolling updates, Prometheus monitoring, GitHub Actions и GitHub Container Registry.

Проект создан как практическая DevOps-лаборатория и portfolio project.