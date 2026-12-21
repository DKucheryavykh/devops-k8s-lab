# Этап 3. Production-like Kubernetes

21 декабря 2026. Ветка feature/devops-lab-v2, HEAD
`f394393afd4db59f9f8d55a0b77199e52fe3cb1c` относится к этапу 2.
Этап 3 оставлен в рабочем дереве. Commit и push не выполнялись при
возобновлении. Разделы 1–5 документируют первую попытку. Итоги
восстановления и испытаний приведены начиная с раздела 6. Финальная приёмка приведена в разделе 9.

## 1. Контрольные точки и состояние кластеров

- Перед commit этапа 2 сверены SHA256 всех шести файлов с принятым отчётом.
  Поиск типовых секретов не дал совпадений. Проверки git diff --check и
  git diff --cached --check успешны, pytest 8/8 за 1,64 с. Создан разрешённый
  локальный commit `feat: implement resilient compose load balancing`.
  Сразу после него рабочее дерево было чистым. Push не выполнялся.
- devops-lab-audit существовал при preflight. Действий с его ресурсами не
  выполнялось. Последний известный успешный снимок предыдущего этапа
  показывал три Ready node. Текущее состояние Ready отдельно не запрашивалось.
- Для devops-lab-v2 проверены свободный 127.0.0.1:18081 и отдельный путь
  KUBECONFIG. При создании использован --retain. Контейнеры
  devops-lab-v2-control-plane, devops-lab-v2-worker и devops-lab-v2-worker2
  при последней проверке были Up. У control-plane опубликованы
  127.0.0.1:37237 → 6443 и 127.0.0.1:18081 → 30080. API не поднялся.
  Рабочий kubeconfig не создан. Контейнеры оставлены для диагностики.
  Присутствие имени в kind get clusters не подтверждает готовность.
- Временный каталог первой попытки находился вне Git.
  Содержит pre, create, failure, bootstrap-diagnosis, diagnose2, tests,
  build, render, cni.yaml, gateway.yaml, rbac.yaml, ms.yaml, get.py,
  OCI-архивы cni.tar, edge.tar, ms.tar и логи. Каталог может исчезнуть
  при перезагрузке. Не включать его в Git, не публиковать полный kubeadm log.
  Отдельный путь конфигурации для продолжения — `$s/config`, где s обозначает
  этот каталог. Никогда не подставлять конфигурацию старого кластера.

## 2. Блокирующая проблема

При запуске kubeadm до установки CNI на всех трёх новых узлах воспроизведено:

```text
failed to create CRI service: failed to create cni conf monitor for default:
failed to create fsnotify watcher: too many open files
io.containerd.grpc.v1    cri    -    error
inotify_init1 fd=-1 Too many open files
unknown service runtime.v1.RuntimeService
```

Установленные значения fs.inotify.max_user_instances=128,
fs.inotify.max_user_watches=524288. У PID 1 в контейнере Max open files
1073741816. Проверка открытия одного inotify instance новым процессом
вернула EMFILE даже при низком количестве его открытых дескрипторов.
Наиболее вероятна исчерпанная квота экземпляров inotify для UID 0, общая
для узлов. Конкретный потребитель квоты не установлен. Сам containerd
active, но его CRI plugin не инициализировался. Kubelet не может обратиться
к CRI, запрос к API из control-plane получил connection refused. Установка
CNI ещё не началась. Ошибку нельзя приписать Kindnet или приложению.

При первой попытке разрешения на изменение лимита не было.
Перед возобновлением пользователь разрешил временное повышение до 512.

## 3. Что реализовано в рабочем дереве

Аудит выявил две расходящиеся реализации, latest/Always в Helm, локальный
latest в standalone, старый ingress-nginx patch без самостоятельного kind,
отсутствие startupProbe, PDB, HPA, полноценного securityContext, сетевых
ограничений и правил размещения. Старые requests 50m/64Mi оставляли мало
памяти сверх измеренного среднего 63,48 MiB. В этапе 2 средняя нагрузка
трёх backend за короткую серию достигала примерно одного ядра суммарно.
Новые requests 100m/96Mi и limits 500m/192Mi — стартовая гипотеза для
проверки HPA, а не результат нагрузочного теста Kubernetes.

- kind-config.yaml задаёт три узла, два lab.dev/worker=true, отключение
  встроенного CNI, serverTLSBootstrap и loopback NodePort 30080.
- kubernetes/namespace.yaml задаёт devops-v2 и PSS Restricted v1.37.
  Удалены дублирующие kubernetes/{configmap,deployment,service,ingress}.yaml,
  старый ingress-nginx-controller-patch.yaml и Helm templates/ingress.yaml.
  Основной способ установки приложения теперь Helm. До завершения bootstrap
  нельзя применять каталог kubernetes целиком на чистом кластере.
- helm/devops-demo 0.2.0. Общий selector, ClusterIP 80 → http:8080,
  RollingUpdate 0 unavailable/1 surge, minReadySeconds 5, preStop sleep 5,
  grace 35 с при Gunicorn graceful_timeout 20 с, startup/readiness/liveness.
  Мягкий spread ScheduleAnyway позволяет переселение при drain. Равномерность
  требуется проверить. PDB minAvailable 2. При HPA Deployment не задаёт
  replicas, autoscaling/v2 управляет 3–6 на 65% CPU, стабилизация снижения 60 с.
  После установки обязательно дождаться реальных трёх Ready реплик.
- UID/GID и fsGroup 10001, RuntimeDefault, read-only root, drop ALL,
  allowPrivilegeEscalation=false, отключено монтирование ServiceAccount,
  отдельный на Pod memory emptyDir 32Mi для /tmp и mmap-файлов.
- Две NetworkPolicy: default-deny ingress/egress для выделенного namespace
  и разрешение TCP/8080 от Traefik в lab-edge и Prometheus в monitoring
  по совмещённым селекторам namespace и Pod. Сетевые политики L3/L4
  не фильтруют URL. HTTPRoute разрешает только Exact / на app.lab.test.
- kubernetes/edge.yaml — заготовка GatewayClass, Gateway, NodePort,
  ServiceAccount, двух Traefik и PDB. Ссылка на контроллер
  traefik.io/gateway-controller, listener 8000. RBAC ещё требуется связать.
- app/app.py и tests/test_app.py добавляют управляемое локальным файлом
  снятие готовности. При APP_READINESS_FILE=/tmp/unready наличие файла
  даёт /ready HTTP 500, /health и / остаются доступными. Внешнего endpoint
  управления нет. Удаление файла возвращает 200.
- scripts/k8s/metrics.py — заготовка проверки serving CSR по имени узла,
  подписи, SAN и назначению, генерации отдельной CA и leaf для Metrics Server
  и переопределения APIService.caBundle. Скрипт не запускался. Нужна проверка
  повторного запуска, обработки Secret и SAN. Не применять исходный ms.yaml
  напрямую: там insecureSkipTLSVerify=true. TLS-проверки не отключались.
- .github/workflows/ci.yml переключён на новый namespace и gateway.host.
  monitoring/servicemonitor.yaml нацелен на devops-v2 для будущей установки.
  В старом кластере эти изменения не применялись. README, полный bootstrap
  и сценарии интеграционного тестирования ещё не готовы.

## 4. Версии и артефакты

kind 0.33.0, kubectl 1.38.0 и Kubernetes 1.37.0 находятся в допустимом
диапазоне разницы minor для клиента. Helm 3.22.2. Локальный проверенный
образ devops-lab-audit-node:v1.37.0 использовался только как неизменённая
копия kindest/node из кэша. Сам старый кластер не использовался.

| Компонент | Версия | SHA256 индекса |
|---|---|---|
| kindest/node | v1.37.0 | a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5 |
| ghcr.io/aojea/kindnetd | v1.8.5 | 7d0bfbaaae38ce21128e5791307ed9db82f8305ea5ed9e1080ddca3b1851858e |
| docker.io/library/traefik | v3.8.3 | 1b619d8d1a5b81c0669c88bb131d09e8fbf578f5105e6d4bc516121ef7db0a09 |
| registry.k8s.io/metrics-server/metrics-server | v0.9.2 | 4d9d1c00911c693b5c17f5306c76955822a9c4b822ae6e8d37ff6829b5eadbd1 |

Выбран полный [Kindnet](https://kindnet.es/docs/user/network-policies/) с
kube-network-policies. Поддержка заявлена, реальное применение на данном
ядре WSL2 не подтверждено. [Traefik 3.8.3](https://github.com/traefik/traefik/blob/v3.8.3/docs/content/reference/install-configuration/providers/kubernetes/kubernetes-gateway.md)
поддерживает HTTPRoute Core для Standard v1.7.0, выбран patch Gateway API
v1.7.1. Один процесс совмещает controller и proxy, что удобно для 15 GiB RAM.
Runtime-совместимость точной комбинации остаётся открытой.

SHA256 скачанных манифестов для последующей фиксации в bootstrap:

```text
ddedf0b1c381a82b5ad9ed13c7aa6ae785f2c9c325ea21edd5a6d7bd6785ee2b  cni.yaml
cf9ea2a1d53aec68bacc6cc47985cdd8143b6fb217ef6e6944693555acb67f54  gateway.yaml
50cb579ef658134f7d372c7b478da79de8d93687c27c7ce290c93c9df89a1190  rbac.yaml
2c8b89d78dadd8e0b73c8d00a684d5e5e067f622616ef0f6af9b0278638cf504  ms.yaml
```

## 5. Архив проверок до восстановления CRI

| Проверка | Статус | Доказательство |
|---|---|---|
| Проверки и commit этапа 2 | PASS | 8 passed, 6/6 хешей, f394393 |
| Проверка свободного порта до создания | PASS | 18081 не занят до запуска |
| Загрузка компонентов и проверка слоёв | PASS | Сохранены три OCI-архива и манифесты |
| Создание devops-lab-v2 | FAIL | Ошибка kubeadm init до старта API |
| CRI / inotify | FAIL | 3/3 узла вернули EMFILE |
| helm lint helm/devops-demo | PASS | 1 chart linted, 0 failed, INFO icon |
| helm template devops-demo helm/devops-demo -n devops-v2 | PASS | 8 ресурсов, включая две NetworkPolicy |
| Pytest с новой проверкой readiness | PASS | 9 passed in 1.56s |
| Docker build локального приложения | PASS | devops-lab-v2-app:2.0.0-local, индекс sha256:a052336479330cf23ff4b2a1cdba81f50de45bb3385f5689ea92ef46d29f5b1c |
| Установка CNI, CoreDNS, Gateway API, Metrics Server | NOT TESTED | Нет доступного API |
| Server-side dry-run, PSS, Helm install, 3/3 Ready | NOT TESTED | Нет доступного API |
| 1000 запросов, распределение, сырые метрики и p50/p95/p99 | NOT TESTED | Нет endpoint Gateway |
| Удаление Pod, readiness 500 с DNS, rollout, rollback | NOT TESTED | Только unit-тест обработчика |
| Drain, PDB, uncordon и HPA | NOT TESTED | Нет работающего кластера |
| NetworkPolicy allow/deny и закрытие /metrics | NOT TESTED | YAML не доказывает эффект |
| Реальные права, ресурсы, tmpfs, cgroups | NOT TESTED | Pod не запущены |

HTTP-ошибки, latency и сроки восстановления в этом кластере не измерялись.
Нельзя выдавать результаты этапов 0–2 за данные этапа 3.

## 6. Возобновление 21 декабря

Сведения выше относятся к первой попытке. После перезапуска WSL лимит
fs.inotify.max_user_instances уже 512, sudo не потребовался. На трёх узлах
crictl version показал containerd v2.3.4 и RuntimeApiVersion v1. У старого
v2 запрос kubernetes-admin получил Forbidden, через super-admin был виден
единственный NotReady control-plane без роли. Пересоздан только devops-lab-v2.
Оба worker присоединились. Подтверждены serving CSR. Отдельный kubeconfig
в приватном временном каталоге. Старые файлы /tmp отсутствовали. Все четыре
скачанных YAML совпали по SHA256. CRD Standard установлены server-side.
kind load docker-image с --all-platforms вернул content digest not found.
Применён импорт через docker save --platform linux/amd64 и ctr images import.

### Контрольная точка после установки

- PASS 3/3 Ready v1.37.0, 3/3 Kindnet, 2/2 CoreDNS. Работает top nodes.
- PASS dry-run=server всех 8 объектов, Helm revision 1, 3/3 Ready.
- PASS security на трёх Pod, 10001:10001, Seccomp 2, NoNewPrivs 1,
  CapEff 0, CPU 500m, RAM 192 MiB, root ro, tmp rw, файлы обоих workers.
- PASS policy. На 10.244.1.224:8080/metrics monitoring/check-yes получил
  200, monitoring/check-label и lab-denied/check-ns получили timeout.
  На 10.244.2.236:8000/ контрольный клиент получил 200, приложение timeout.
  Временные клиенты и созданные для них namespace отправлены на удаление.

### Gateway и отказ одной реплики

Обе попытки docker pull traefik:v3.8.3 не дали локального образа в пределах
таймаутов 150 и 240 с. Через Registry API и SOCKS5 получены индекс, manifest
linux/amd64 и слои. SHA256 проверен на каждом шаге. Импортирован manifest
dcd30d229a11fabc2294845349b5a5b12b9d7a7a7fba5fde72c799394e1de56d.
Первичная конфигурация RBAC дала forbidden для TCPRoute, Gateway Unknown,
GET / 404. В RoleBinding обоих namespace добавлены права через lab-gateway-local.
После рестарта Programmed, Accepted и ResolvedRefs истинны. Два Traefik Ready.

| Сценарий | Статус | HTTP 200 / всего | p50 / p95 / p99, мс | Время и результат |
|---|---|---|---|---|
| Gateway | PASS | 1000/1000 | 4,365 / 22,085 / 39,969 | 334, 332, 334 по hostname |
| Удаление | PASS | 89/89 | 3,477 / 4,111 / 9,706 | 6,400 с до трёх готовых endpoints и удаления старого Pod |
| Readiness | PASS | 155/155 | 3,489 / 4,990 / 6,191 | 4,663 с до ready=false, 2,523 с до возврата |
| После исключения | PASS | 50/50 | 2,551 / 3,607 / 5,911 | 27 и 23 ответа двух оставшихся Pod |

Во время 1000 GET / UID и IP сохранились. С нуля выросли одинаково три
независимо прочитанных ряда на каждом Pod — app_requests_total для GET /
2xx, histogram_count и bucket +Inf. Сумма дельт каждого ряда 1000.
Суммы длительностей Flask 0,040591, 0,041107 и 0,034420 с. Это время
обработки приложения. Перцентили в таблице измерены снаружи по полному
HTTP-запросу, включая TCP, методом ближайшего ранга. Через публичный listener
/metrics, /metrics?x=1, /%6Detrics и /health вернули 404.
Readiness проверена по прямым ответам 500 и 200 для /ready и /health.
DNS Service остался 10.96.164.32 до, во время и после сбоя, UID Pod не
изменился. Контрольный файл удалён. Интервалы определены опросом с шагом
1 с плюс длительность kubectl, краткие провалы между запросами возможны.

### Обновление и обслуживание узла

| Проверка | Статус | HTTP 200 / всего | p50 / p95 / p99, мс | Длительность операции |
|---|---|---|---|---|
| Upgrade | PASS | 407/407 | 3,387 / 4,156 / 5,252 | 33,000 с |
| Rollback | PASS | 386/386 | 3,404 / 4,060 / 5,691 | 31,311 с |
| Drain, возврат узла и перераспределение приложения | PASS | 542/542 | 3,314 / 3,961 / 4,928 | 44,286 с |

При upgrade config.appMessage изменён на Stage3V2. Все Pod заменились.
В revision 2 checksum начинался с 833c7825. Rollback к revision 1 создал
revision 3 с исходным checksum 40c9a906 и сообщением Running from Helm.
После каждого перехода дополнительно проверено 40 ответов всех трёх Pod.
В процессе перехода оба сообщения наблюдались одновременно, как ожидается
при поэтапном обновлении. Время включает проверки после замены.

На worker было две реплики из трёх. При minAvailable 2 разрешено одно
вытеснение. API отклонил второе с сообщением Cannot evict pod as it would
violate the pod's disruption budget. Через 5 с kubectl повторил запрос.
Все три Pod стали Ready на worker2. После uncordon и rollout restart
приложение снова заняло два worker. Две реплики Traefik остались на worker2.
Сам uncordon не перемещает уже работающие Pod. В verify.py добавлена
отдельная проверка и балансировка edge.

Негативная проверка PSS через kubectl run pss-check --dry-run=server
без securityContext вернула Forbidden с restricted:v1.37 по четырём
требованиям. Такой Pod не был создан.

### Контролируемая нагрузка и ресурсы

В покое kubectl top pods показал 1–2m CPU и 63–64 MiB на приложение.
Для сравнения на этапе 2 backend занимал в покое 62,39–62,59 MiB по
другому измерителю Docker. Это разные методы учёта. При 10 параллельных
клиентах прошли 24 978 GET /, все HTTP 200, p50/p95/p99 составили
10,783 / 34,910 / 53,655 мс. На отметке 34,18 с CPU трёх исходных Pod
составлял 310m, 272m и 318m, память 65, 64 и 65 MiB. HPA показывал
171% при цели 65%. Метрики HPA и top обновляются в разные моменты.
Событие SuccessfulRescale подтвердило переход к шести репликам по CPU.
Deployment достиг 6/6 Ready и Available. Новые Pod дали 252, 250 и 250
ответов до остановки нагрузки. Сценарий прекращает нагрузку при росте
числа Ready. Это проверка реакции, длительная пропускная способность
шести реплик не измерялась.

При старте и замене Pod отмечены FailedGetResourceMetric и
FailedComputeMetricsReplicas. Первые выборки отсутствовали, затем API
предоставил CPU без ручного вмешательства. В период отсутствия метрик
нельзя рассчитывать на немедленное масштабирование. Запрос 96Mi оставляет
около 31 MiB над максимальной зафиксированной выборкой. 100m CPU даёт
цель масштабирования 65m на реплику. Лимит 500m оставляет запас относительно
318m. Это стартовые значения. Нужен более длинный профиль нагрузки для
оценки пиков и CPU throttling.

После завершения нагрузки за 88,920 с численность вернулась к трём Ready
Pod и трём готовым endpoints. В первом снимке HPA ещё отражал шесть
реплик. Позднее SuccessfulRescale с All metrics below target и статус
HPA подтвердили три реплики. Окно стабилизации 60 с не включает задержку
сбора CPU, синхронизацию контроллера и завершение Pod.

### Диагностика размещения Traefik

FAIL первой попытки. После rollout restart обе реплики переместились с
worker2 на worker. Ожидание распределения завершилось TimeoutError.
ScheduleAnyway допускает такое размещение. В ходе rolling update scheduler
учитывает ещё работающие старые Pod. После их удаления итоговое распределение
может оказаться неравномерным. Исправленный сценарий выводит из работы
только одну реплику через policy/v1 Eviction с PDB minAvailable 1.

PASS повторной попытки. API вернул 201. Через 4,781 с по одному Ready
Traefik работало на каждом worker. После замены подтверждён GET / 200.
На этот отдельный интервал нет непрерывной серии HTTP-запросов.

## 7. Итоговая матрица

| Проверка | Статус | Результат |
|---|---|---|
| CRI, Kubernetes, CNI и DNS | PASS | v1.37.0, 3/3 Ready, DNS разрешается во время отказа |
| Pytest, helm lint, template, Docker build | PASS | Сохранённые успешные проверки раздела 5, исходники приложения с тех пор не менялись |
| Server-side dry-run, Helm, Service и probes | PASS | 8 ресурсов, 3/3 Ready, EndpointSlice, startup и liveness настроены, рестартов в финальном снимке нет |
| Gateway API | PASS | Programmed, Accepted, ResolvedRefs, 2/2 Traefik, Host app.lab.test |
| Внешний доступ к метрикам закрыт | PASS | HTTP 404 при работающем GET / |
| NetworkPolicy | PASS | 2 положительных контроля и 3 таймаута, проверены ingress и egress |
| Счётчик, histogram и балансировка | PASS | 1000 ответов 200, сырые дельты совпали по каждому hostname |
| Удаление и readiness | PASS | Восстановление, исключение из трафика без потери DNS |
| Upgrade и rollback | PASS | 3 ревизии, проверены все Pod и сообщения |
| PDB, drain и uncordon | PASS | Реальный отказ eviction и успешный повтор, worker возвращён |
| HPA и Metrics Server | PASS | 3 → 6 → 3, 24 978 ответов 200 |
| PSS, securityContext и cgroup v2 | PASS | Restricted отклоняет небезопасный Pod, фактические параметры трёх контейнеров проверены |
| Первая попытка создания, импорт всех платформ, pull Traefik, исходный RBAC, полный restart edge | FAIL | Причины и успешно применённые обходы описаны выше |
| Bootstrap на новом кластере | PASS | Автоматическая установка и проверка с отдельным KUBECONFIG, см. раздел 9 |
| Принудительный отказ liveness | PASS | Перезапуск контейнера при неизменном UID Pod, см. раздел 9 |
| Отказ физического хоста, длительная нагрузка | NOT TESTED | За пределами проверенных сценариев |
| Scraping реальным Prometheus в v2 | NOT TESTED | Проверено разрешение для клиента с меткой будущего Prometheus. Operator не устанавливался |

## 8. Воспроизведение и ограничения

Для создания нового окружения и работы с существующим см. раздел Kubernetes
в README. Для текущего экземпляра из корня проекта в Bash:

```bash
export KUBECONFIG="$(mktemp -d)/config"
kind get kubeconfig --name devops-lab-v2 > "$KUBECONFIG"
kubectl --context kind-devops-lab-v2 -n devops-v2 get pods,hpa,pdb
curl --noproxy '*' -H 'Host: app.lab.test' http://127.0.0.1:18081/
python3 -u scripts/k8s/verify.py security policy gateway deletion readiness rollout drain hpa
```

Последняя команда выполняет активные сценарии с изменением ресурсов.
Применять только в выделенной лаборатории. В основном прогоне сценарии
запускались группами, перераспределение Traefik отдельно после HPA.
Для нового кластера bootstrap.sh использует закреплённый kindest/node,
локальную сборку Docker, проверки SHA256 YAML и индексов образов, импорт
amd64. В текущем запуске использована локальная копия узлового образа
и ранее собранный из этих же исходников образ приложения. Для Traefik
в скрипт перенесён резервный способ получения OCI из Registry API.
Для быстрой повторной сборки с изменённым кодом нужен новый тег, импорт
на все узлы и helm upgrade с image.tag. Повтор локального тега сам по
себе не инициирует rollout.

Скрипт metrics.py принимает только проверенные serving CSR и создаёт
отдельный TLS Secret при первичной установке. Проверка сертификата kubelet
использует CA ServiceAccount, APIService получает CA лабораторного сервера.
Скрипт установки рассчитан на новый кластер. Повторно с файлом ms.yaml
при существующем Secret не запускать. Запланировать обновление сертификатов
до истечения срока. Без аргументов можно обработать новые CSR.

RBAC Traefik разрешает чтение secrets только в lab-edge и devops-v2.
Не помещать в эти namespace посторонние секреты. Контроль меток клиентов
важен для NetworkPolicy. Приложение не имеет исходящего доступа, DNS
в испытании проверялся из отдельного клиента. Входной listener HTTP
локальный. Один Docker-хост, один control-plane и один опубликованный
NodePort остаются общими точками отказа. PDB регулирует добровольные
вытеснения, прямое удаление Pod и отказ узла им не предотвращаются.
Перед дальнейшим расширением рекомендуется провести длительное испытание,
проверить ротацию TLS и закрепить контроль распределения после обслуживания.
Кластер devops-lab-audit не изменялся. Этап 4 не начат.

## 9. Stage 3 Acceptance · 21 декабря 2026

**READY FOR COMMIT** · devops-k8s-lab · feature/devops-lab-v2 · HEAD f394393

Автоматическая установка на новом кластере и восстановление контейнера
подтверждены. Принятые нагрузочные и аварийные испытания основной лаборатории
не повторялись. Commit, push и работы этапа 4 не выполнялись.

### Стенд и границы проверки

Ubuntu WSL2, 12 CPU, 15 GiB RAM, доступно 11 GiB, свободно 940 GiB диска.
Лимит inotify 512 уже действовал. Порт 18081 занят основным кластером,
пробный bind 127.0.0.1:18082 успешен. Временный devops-lab-v2-acceptance
получил отдельный KUBECONFIG и тег devops-lab-v2-app:2.0.0-acceptance.
Параметры переданы через LAB_CLUSTER, LAB_PROXY и LAB_NODE_CACHE.
Команды воспроизведения приведены в README.

| Проверка | Итог | Доказательство |
|---|---|---|
| bash scripts/k8s/bootstrap.sh | PASS | Код 0, Helm deployed revision 1, 8 объектов прошли dry-run API |
| Узлы и приложение | PASS | Kubernetes 1.37.0, 3/3 Ready, Deployment 3/3 Available, размещение 1+2 |
| Gateway и HTTPRoute | PASS | Programmed, Accepted и ResolvedRefs True. GET / с Host app.lab.test вернул JSON приложения Running from Helm |
| Traefik | PASS | 2/2 Ready, по одному Pod на каждом worker без ручного перераспределения |
| Metrics Server | PASS | 1/1 Ready, APIService Available, top nodes вернул 3 строки, top pods показал все реплики |
| Принудительный отказ liveness | PASS | Три таймаута /health, одно событие Killing по liveness, restartCount 0 → 1 при прежнем UID Pod |
| Статические проверки | PASS | helm lint 1 chart, 0 failed, INFO icon. pytest 9 passed in 1.79s. bash -n и Ruff успешны |
| Публикуемые файлы | PASS | 41 файл, включая 13 новых. Проверки git diff --check HEAD и --no-index для новых файлов. Поиск типовых секретов, приватных ключей, kubeconfig, персональных путей и адресов прокси не дал совпадений |
| Очистка | PASS | Временный кластер, три его узла и тег удалены, порт снова свободен. Остались devops-lab-audit и devops-lab-v2 |

### Восстановление и размещение

В одном Pod сценарий verify.py liveness приостановил обработчики Gunicorn
через SIGSTOP. Манифест и probe не менялись. Ready снята через 5,840 с.
Kubelet сообщил «Container app failed liveness probe, will be restarted».
Все три endpoint снова готовы через 54,824 с от начала отказа. Через
дополнительные 2,013 с получен ответ Gateway от восстановленного Pod.
Идентификатор контейнера изменился. Exit 137 относится к процессу инъекции
в kubectl exec, у предыдущего контейнера exit 0. Интервалы включают опрос API.

ScheduleAnyway с maxSkew 1 позволяет сохранить две реплики при drain
одного worker, но допускает совместное размещение. Строгая anti-affinity
по hostname в такой ситуации оставила бы одну реплику Pending. После
uncordon важна проверка размещения и при необходимости одно вытеснение
с соблюдением PDB. Эти узлы используют общий физический хост.

### Повторный запуск, ошибки и ограничения

- bootstrap.sh отклонил существующие файл и кластер. import.sh успешно
  повторил импорт на три узла, отклонил отсутствие аргументов и образа.
- metrics.py разрешил повторную проверку CSR, отклонил неверный SHA256
  манифеста и повторное создание Secret. UID Secret сохранился.
- traefik.py отклонил повреждённый кэш. Приёмка началась с сетевой
  загрузки OCI через Registry API. Во время приёмки добавлены отложенное
  получение авторизации и атомарная запись архива. Повтор проверен
  отдельно из кэша без сети. Сравнение полного состава архивов выявило
  исключение неиспользуемого мультиплатформенного индекса. Все 8 нужных
  файлов идентичны, digest и повторный импорт в containerd проверены.
- verify.py отклонил неверное окружение, запуск с отключёнными assert и
  неизвестный сценарий. Инъекция liveness ограничена кластером приёмки.
- Прямая установка pip не смогла использовать SOCKS без дополнительного
  модуля. Колёса скачаны curl с TLS, проверены по SHA256 и установлены
  из локального каталога в изолированный venv.
- **NOT TESTED** — установка на пустом Docker-хосте без кэша. Новый кластер
  создан с нуля, использованы проверенные локальные образы узла, Kindnet,
  Metrics Server и слои Docker BuildKit. Полный повтор после изменения
  упаковки OCI не проводился. Проверка секретов ограничена содержимым
  рабочей версии и шаблонами поиска, история Git не сканировалась.

Основание для приёмки — автоматическое развёртывание без ручного исправления
ресурсов, рабочий маршрут, реальные метрики и подтверждённый перезапуск
контейнера. Блокирующих дефектов по критериям этапа 3 не осталось.
