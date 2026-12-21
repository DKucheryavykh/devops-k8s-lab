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
        ServiceMonitor (optional)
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
- Prometheus Operator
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

### Существующий кластер и испытания

```bash
export KUBECONFIG="$(mktemp -d)/config"
kind get kubeconfig --name devops-lab-v2 > "$KUBECONFIG"
kubectl -n devops-v2 get pods,hpa,pdb
curl --noproxy '*' -H 'Host: app.lab.test' http://127.0.0.1:18081/
python3 -u scripts/k8s/verify.py security policy gateway deletion readiness rollout drain hpa
```

Запускайте проверки только в выделенной лаборатории без постороннего
трафика. Имена сценариев можно передавать по одному. Тесты создают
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
срок leaf 365 дней. Для новых serving CSR выполните
`python3 scripts/k8s/metrics.py` с выделенным KUBECONFIG.
Результаты и ограничения приведены в [отчёте](docs/audit/stage-3.md).

## Container Registry

GitHub Actions собирает Docker-образ и публикует его в GitHub Container Registry:

```text
ghcr.io/dkucheryavykh/devops-k8s-lab
```

Создаются два варианта тега:

```text
latest
<git-commit-sha>
```

Для лаборатории bootstrap собирает локальный образ из рабочего дерева.
Helm использует devops-lab-v2-app:2.0.0-local с imagePullPolicy Never.

## Monitoring

Metrics Server обслуживает HPA. Схема ниже описывает дополнительную
установку Prometheus Operator и ServiceMonitor, которая не входит в bootstrap.

```text
Prometheus
    |
    v
ServiceMonitor
    |
    v
Kubernetes Service
    |
    +--> Pod 1 /metrics
    +--> Pod 2 /metrics
    +--> Pod 3 /metrics
```

ServiceMonitor обнаруживает приложение по Kubernetes labels.

Приложение экспортирует метрики:

```text
app_requests_total
app_request_duration_seconds
app_uptime_seconds
```

При установке Operator и настройке селекторов Prometheus собирает метрики отдельно с каждой реплики приложения.

## CI/CD

Pipeline реализован с помощью GitHub Actions:

```text
Push / Pull Request
        |
        v
     Checkout
        |
        v
Python syntax validation
        |
        v
Docker Compose validation
        |
        v
     Helm lint
        |
        v
   Helm template
        |
        v
  Docker Buildx
        |
        v
   Build image
        |
        v
   Push to GHCR
```

При `push` в `main` Docker-образ автоматически собирается и публикуется в GHCR.

Для авторизации используется встроенный `GITHUB_TOKEN`, поэтому отдельный registry password в репозитории не хранится.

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