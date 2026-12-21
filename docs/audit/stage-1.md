# Этап 1. Gunicorn, метрики и контейнер

## Что изменилось

Два sync worker Gunicorn имеют независимую память. Раньше каждый scrape читал
глобальную переменную случайного worker. Теперь каждый процесс обновляет
свои mmap-файлы, а новый CollectorRegistry с MultiProcessCollector при каждом
GET /metrics читает данные всех workers одного master.

В Docker переменная PROMETHEUS_MULTIPROC_DIR задана до импорта приложения.
В конфигурации Gunicorn preload отключён. При старте master hook on_starting
создаёт приватный каталог или проверяет владельца и режим доступа, очищает
старые файлы метрик и сохраняет общее время старта. Каталог должен принадлежать
единственному master. Нельзя делить его между Pod или параллельными master.
При запуске нескольких серверов на хосте назначайте каждому отдельный каталог
режима 0700. Не используйте горячую замену master с общим каталогом.

В child_exit вызов mark_process_dead удаляет live gauges завершившегося worker.
Файлы counter и histogram остаются до нового запуска master, чтобы сохранить
накопленные значения. Частая смена workers увеличивает число файлов и стоимость
scrape. Размер tmpfs следует контролировать. Полный перезапуск master обнуляет
счётчики штатно.

| Метрика | Семантика |
|---|---|
| app_requests_total | Число ответов Flask с labels method, route, status_class |
| app_request_duration_seconds | Время от before_request до after_request в секундах, labels method и route |
| app_uptime_seconds | Время жизни master по монотонным часам, gauge livemostrecent |

Для совместимости сохранены четыре HTTP-пути и поля JSON. Старый counter
учитывал только корневой путь. Теперь для прежней выборки используйте
`app_requests_total{method="GET",route="/",status_class="2xx"}`.
Служебные пути /metrics, /ready, /health исключены. Неизвестные методы
попадают в OTHER, запросы без совпавшего правила Flask в unmatched.
Класс статуса содержит 2xx, 4xx или другой класс ответа. Измерение
не включает сетевую передачу, очередь Gunicorn и ошибки до входа во Flask.

В multiprocess-режиме стандартные process collectors не дают корректной
агрегации CPU и RAM. В выдаче отсутствуют process_cpu_seconds_total и
process_resident_memory_bytes. Для ресурсов использован kubelet stats API.
См. [ограничения prometheus_client](https://prometheus.github.io/client_python/multiprocess/).

## Воспроизведение

Все команды выполняются из корня проекта на Linux с CPython 3.12. Для
интеграционного теста нужны /proc и возможность открыть loopback-сокет.
Файлы зависимостей фиксируют версии и SHA256 wheels для Linux amd64 и arm64.
Проверена платформа amd64. В образ устанавливается только runtime-набор.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pip check
.venv/bin/python -m pytest -q
```

Интеграционный тест использует отдельный процесс Gunicorn и временный каталог.
Он отправляет 120 конкурентных запросов, проверяет монотонность, завершает
один worker через SIGTERM, ждёт замены и проверяет счётчик после запроса 121.

```bash
image=devops-lab-stage1:local-$(date +%s)
docker build -t "$image" .
id=$(docker run -d --read-only --cap-drop=ALL --security-opt=no-new-privileges \
  --tmpfs /tmp:rw,noexec,nosuid,nodev,size=32m,mode=1777 \
  -p 127.0.0.1::8080 "$image")
addr=$(docker port "$id" 8080/tcp)
sleep 8
docker inspect --format '{{.State.Health.Status}}' "$id"
curl -fsS "http://$addr/"
curl -fsS "http://$addr/metrics"
docker stop --time 25 "$id"
docker inspect --format '{{.State.ExitCode}}' "$id"
docker rm "$id"
```

### Проверка действующего тестового релиза

Нужны отдельный KUBECONFIG для devops-lab-audit и три готовых Pod с новой
версией. Для точной дельты исключите посторонний пользовательский трафик.
Скрипт создаёт нагрузку из одного Pod через Service DNS. Он читает сырые
метрики напрямую с каждого Pod IP между партиями по 100 запросов.

```bash
test "$(kubectl config current-context)" = kind-devops-lab-audit || exit 1
ns=devops-stage1-tu8j
kubectl -n "$ns" get pods -o wide
selector=app.kubernetes.io/instance=stage1
ips=$(kubectl -n "$ns" get pods -l "$selector" -o jsonpath='{.items[*].status.podIP}')
kubectl -n "$ns" exec -i deploy/stage1 -- python - stage1 $ips < tests/verify_service.py
```

Для нового изолированного теста после сборки загрузите образ в kind и
установите chart в свободный namespace. Следующий блок нужен только при
создании нового релиза. Для HTTP-теста передайте его namespace в предыдущий блок.

```bash
test "$(kubectl config current-context)" = kind-devops-lab-audit || exit 1
ns=devops-stage1-$(date +%s)
kind load docker-image "$image" --name devops-lab-audit
helm install stage1 helm/devops-demo -n "$ns" --create-namespace \
  --set image.repository=devops-lab-stage1 --set-string image.tag="${image#*:}" \
  --set image.pullPolicy=IfNotPresent --set ingress.enabled=false --wait
```

Для мониторинга в лаборатории использован отдельный ServiceMonitor в monitoring
на основе monitoring/servicemonitor.yaml с уникальным metadata.name и новым
namespaceSelector.matchNames. ServiceAccount monitoring/audit-prom получил
локальную RoleBinding с правами get/list/watch на services, endpoints, pods
и endpointslices в новом namespace. Исходный монитор остался без изменений.
Дождитесь обнаружения всех целей и нескольких scrape до проверки resets.
В запросах замените namespace, если создали другой релиз.

```promql
up{namespace="devops-stage1-tu8j"}
resets(app_requests_total{namespace="devops-stage1-tu8j"}[10m])
sum(app_request_duration_seconds_count{namespace="devops-stage1-tu8j"})
```

## Результаты 21 декабря 2026 года

* Pytest прошёл 8/8. PyPI и OSV не вернули известных уязвимостей для
  14 закреплённых Python-пакетов. Системные пакеты Debian не сканировались.
* Первый запуск read-only выявил попытку создать сокет управления в /home/app
  при успешном HEALTHCHECK. Для итогового образа отключён control socket.
  UID/GID 10001, CapEff 0, NoNewPrivs 1. При SIGTERM начатый запрос получил
  HTTP 200, master завершился с кодом 0 за 2,91 с. Размер образа снизился
  с 187 477 682 до 182 742 455 байт.
* В namespace devops-stage1-tu8j установлен образ devops-lab-stage1:tu8j-02.
  У исходных Deployment и новой версии по 3/3 Ready. Ограничения read-only,
  capabilities и no-new-privileges проверены в Docker. Helm chart не менялся.
* Первый прогон дал 1000/1000 ответов HTTP 200. Сырые счётчики выросли
  с нуля до 332, 339, 329. Сбор Prometheus подключился уже после начала теста.
* Второй прогон с активными 3/3 targets дал 1000/1000 ответов HTTP 200.
  Счётчики изменились 332 → 684, 339 → 664, 329 → 652. Дельты 352, 325,
  323 совпали с распределением ответов. Histogram count и +Inf выросли
  суммарно на 1000, накопительные buckets упорядочены. Дельта суммы времени
  обработки во втором прогоне составила 0,06616 с.
* В обоих прогонах первый Pod получил SIGTERM для одного дочернего worker
  через os.kill с PID из /proc/1/task/1/children. После замены workers
  значения 332 и 684 сохранились соответственно, как и count и sum гистограммы.
  UID Pod не изменились, рестартов контейнеров нет. Prometheus показал
  0 resets для каждой реплики при 35 измерениях на ряд в окне 10 минут.
* Одновременный снимок kubelet после нагрузки дал 158,66 MiB и 1,58m CPU для
  трёх исходных Helm Pod, 190,45 MiB и 1,94m для трёх новых. Генератор
  нагрузки запускался внутри новой реплики. Это разовые измерения без
  профилирования пиков. Средний working set 63,5 MiB близок к request 64Mi.
