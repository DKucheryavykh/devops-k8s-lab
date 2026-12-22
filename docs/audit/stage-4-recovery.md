# Восстановление после перезапуска WSL · 22 декабря 2026

08:07 UTC+5. Проверяется только kind-devops-lab-v2, выделенный постоянный
kubeconfig с правами 0600. До каких-либо действий по восстановлению три
узла Ready, Kindnet 3/3, kube-proxy уже 3/3 после 6/5/6 перезапусков,
CoreDNS уже 2/2, Metrics Server ещё в CrashLoopBackOff. Все четыре PVC
Bound с прежними PV. Лимит fs.inotify.max_user_instances уже 512.
В предыдущем контейнере kube-proxy-ngtjk в 03:04:06 UTC обнаружено
`failed complete: fsnotify watcher init: too many open files`.

03:03:59–03:04:10 UTC. Одинаковая ошибка создания watcher у трёх kube-proxy.
У PID 1 узлов Max open files 1073741816. Это не измерение лимита
погибших процессов. Совокупность ошибок свежих процессов, прежнего
инцидента с inotify и восстановления после повышения лимита указывает
на исчерпание общей квоты inotify для UID. Точный расход до повышения
и конкретный потребитель не зафиксированы. Уже после загрузки kube-proxy
Kindnet на worker2 не имел двух удалённых маршрутов PodCIDR. В журналах
Kindnet, Traefik и Metrics Server таймауты API через 10.96.0.1:443.
При повторном опросе маршруты появились автоматически. TCP к API и его
ClusterIP работал со всех трёх узлов. Ручной правки маршрутов не было.

| Узел | Прежний IP в SAN | Новый Docker IP и InternalIP | Запрос |
|---|---|---|---|
| control-plane | 172.18.0.7 | 172.18.0.5 | csr-np5gs |
| worker | 172.18.0.5 | 172.18.0.6 | csr-gq6vq |
| worker2 | 172.18.0.4 | 172.18.0.2 | csr-dtbmq |

Вторая причина — несовпадение сертификатов kubelet с адресами Docker.
Проверены CN, организация, SAN, подпись и назначение. Запущен
`LAB_CLUSTER=devops-lab-v2 python3 scripts/k8s/metrics.py` без аргументов.
Одобрены только три проверенных запроса. Повторное чтение сертификатов
подтвердило новые SAN. На 08:08 HTTP снова отвечает, в первом опросе
Prometheus 23/29 UP, два старых x509 и четыре timeout. Ожидается сходимость.

08:08:47 UTC+5. kubectl top nodes вернул три узла, HPA 1%/65%, 3 реплики.
Все 29 целей UP. Оставались три pending, включая PodCrashLooping.
local-path-provisioner завершился в 03:06:45 UTC на чтении ConfigMap
из-за таймаута 10.96.0.1:443. Это не доказательство отсутствия ConfigMap.
Ожидаем штатную повторную попытку kubelet без вмешательства в хранилище.

История до перезапуска проверена запросом на timestamp 1797873798.
По суффиксам Pod 8rdf7=0, nbvg8=41, pt97p=46, sg7qn=42. Все четыре
значения совпадают с отчётом предыдущего вечера. Loki за интервал
[1797873000,1797874800] вернул HTTP 404 от приложения sg7qn (2)
и Traefik 8x5wm (1), r86mx (3). Прочитаны реальные старые записи.

08:09:31 UTC+5. local-path-provisioner записал Started provisioner controller.
При первом прогоне нового скрипта 29/29 UP, 7/7 правил ok, но два алерта
ещё pending. Итог FAIL до окончания сходимости. К 08:10:40 активных
алертов нет, возраст трёх проб up приложения 1,38–3,66 с. В Loki шесть
свежих событий HTTP 200 по каждому из двух namespace за пять минут.
Проба DNS из lab-receiver не дала ответа. Политика receiver запрещает
исходящие соединения, поэтому DNS надо проверять из других источников.

## Итог на 08:11:16 UTC+5 — PASS

Единственное изменение состояния Kubernetes со стороны оператора —
одобрение трёх запросов serving-сертификатов. К моменту начала диагностики
пользователь уже временно повысил лимит до 512. Не выполнялись sysctl,
sudo, изменение Docker, пересоздание кластера, удаление Pod, изменение
PVC, переустановка Helm или принудительные рестарты. devops-lab-audit
не менялся. Нет commit и push. Отдельная проверка на повторном перезапуске
WSL не выполнялась. Устойчивость значения 512 при новой загрузке не гарантирована.

| Контроль | Результат |
|---|---|
| Узлы, Kindnet, kube-proxy | PASS 3/3 каждой группы |
| CoreDNS | PASS 2/2, прямой UDP-запрос к 10.96.0.10 с каждого узла вернул 10.96.164.32 для devops-demo.devops-v2.svc.cluster.local |
| Метрики узлов и HPA | PASS Metrics Server 1/1, top nodes 185m/971Mi, 105m/1228Mi, 102m/793Mi. CPU HPA 1% при цели 65%, replicas 3 |
| Gateway и приложение | PASS Traefik 2/2, Flask 3/3, три GET / с ответом 200, внешний /metrics 404 |
| local-path и PVC | PASS контроллер 1/1, все четыре Bound, идентификаторы PV совпадают с предыдущим отчётом |
| Monitoring | PASS все Pod Ready, включая Operator, kube-state-metrics, три node-exporter, Alertmanager, локальный получатель, Grafana, Prometheus, Loki и Alloy |
| Prometheus | PASS 29/29 UP. 9 kubelet, 3 приложения, 3 node-exporter, по 2 Alertmanager, CoreDNS, Prometheus и Traefik, по одной API server, Operator, Grafana, KSM, Loki и Alloy |
| Правила | PASS ApplicationDown, HighErrorRate, HighLatency, PodCrashLooping, DeploymentReplicasMismatch, HighMemoryUsage, NodeNotReady — health ok. Активные алерты отсутствуют |
| Grafana | PASS lab-prom и lab-loki OK. Gateway & Traefik 4, HPA & Autoscaling 4, Kubernetes Overview 6, Centralized Logging 3, Application Reliability 6. Сверены UID, названия и запросы 23 панелей с файлами репозитория |
| История | PASS точечное сравнение старых рядов Prometheus и чтение старых и новых записей Loki. Непрерывность при выключенной WSL не предполагается. Для Grafana подтверждена доступность provisioned дашбордов, не история ручных правок |

### Доказательства и границы вывода

Исходные ошибки kube-proxy наблюдались у pq8nz, ngtjk, qt2zp в указанном
порядке. Логи Metrics Server и provisioner показывали i/o timeout при
обращении к API. У Prometheus наблюдались ошибки проверки x509 с прежними
адресами. Падение kube-proxy из-за невозможности создать watcher подтверждено.
Прямая связь с квотой inotify наиболее вероятна, но исследовать расход
задним числом нельзя. Не все перезапуски других компонентов содержали
собственную ошибку fsnotify. Сбой API через Service и смена адресов
kubelet объясняют каскад проблем. Адрес API Service уже был исправен при
повторной проверке. Не следует приписывать восстановление маршрутов
одобрению сертификатов. Три запроса на новые сертификаты согласованы после
сверки Docker IP с InternalIP. Проверка TLS оставалась включённой.

Сопоставленные тома:

- Prometheus 5 GiB — pvc-7784d56d-832c-4925-b20b-58da55b6fea1
- Grafana 1 GiB — pvc-39dccd19-ce59-45e2-bd94-be874afba801
- Loki 3 GiB — pvc-3a462674-11fc-40a7-9c60-428a52b0698a
- Alertmanager 1 GiB — pvc-7e446b91-c91c-453b-84dd-4f94c189f211

Вечерняя сверка использовала /api/v1/query с time=1797873798 и
`app_requests_total{namespace="devops-v2",route="/",method="GET",status_class="2xx"}`.
В Loki использован /loki/api/v1/query_range с границами в наносекундах
и запросом `{job="lab-http",namespace="devops-v2"} | json | status="404"`,
затем с namespace lab-edge. Эти даты пригодны только до истечения retention
3d/48h. Для следующего сбоя выбирайте точки по обе стороны остановки WSL.

## Порядок восстановления при следующем старте

Запускать из корня проекта после старта Docker. Понадобятся Python 3,
kubectl, Docker CLI и постоянный файл подключения с правами 0600. Для
обработки CSR также нужны cryptography и PyYAML. Скрипт использует
openssl и Perl из образа узла kind v1.37.0. Внешняя команда timeout
ограничивает общее время, --wait задаёт бюджет повторов включая preflight.

```bash
export KUBECONFIG="$HOME/.kube/devops-lab-v2.yaml"
cat /proc/sys/fs/inotify/max_user_instances
docker ps -a --filter label=io.x-k8s.kind.cluster=devops-lab-v2
timeout 540 python3 -Bu monitoring/scripts/recover.py --wait 360
```

По умолчанию конфигурация не изменяется. Создаются только HTTP-запросы,
DNS-пробы и локальные туннели на 127.0.0.1. Пробы GET / увеличивают
счётчик приложения. Скрипт сверяет имя кластера, адрес API, порты, состояние
узлов Docker, InternalIP и serving SAN. При недоступности Docker, неверном
endpoint или остановленных контейнерах он завершается до изменений. Если
узлы отсутствуют, не запускайте bootstrap поверх существующего состояния.

При ожидающих CSR сначала изучите их запросы и сверяйте адреса с Docker.
Нельзя одобрять запросы с произвольными DNS, IP, signerName или requester.
Для подтверждённых запросов подписи kubelet этого кластера:

```bash
kubectl --context kind-devops-lab-v2 get csr
timeout 540 python3 -Bu monitoring/scripts/recover.py --wait 360 --approve-serving CSR_NAME
```

Замените CSR_NAME всеми проверенными именами через пробел. Флаг разрешает существующему валидатору scripts/k8s/metrics.py одобрить
подходящие Pending kubelet-serving CSR. Валидатор не переустанавливает
Metrics Server и не выпускает новый Secret. Этот путь применён вручную
в инциденте, обёртка протестирована в режиме без изменений после выпуска.
Не включать автоматическое одобрение в фоновую службу. При несоответствии
проверить конкретный запрос и остановиться.

Если kube-proxy снова падает, проверьте предыдущие логи и действующий
лимит до любых изменений. Низкое число само по себе не доказывает отказ.
Постоянное изменение квоты возможно только после отдельного согласования.
При нормальном лимите дайте kubelet время на повтор запуска и Prometheus
на обновление рядов. Ошибка в ходе ожидания не повод удалять данные.

```bash
kubectl --context kind-devops-lab-v2 -n kube-system logs ds/kube-proxy --previous --tail=10
kubectl --context kind-devops-lab-v2 -n kube-system get pods -o wide
kubectl --context kind-devops-lab-v2 -n monitoring get pods,pvc
kubectl --context kind-devops-lab-v2 -n devops-v2 get hpa
kubectl --context kind-devops-lab-v2 top nodes
```
