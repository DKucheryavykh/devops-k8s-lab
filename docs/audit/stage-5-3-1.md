# Этап 5.3.1 — Argo CD Foundation

**Итог 5.3.1 — PASS.** Первичные результаты ниже сохранены для истории.
Закрытие замечаний описано в разделе «Завершение 5.3.1». 5.3.2 — HOLD.


Новая ветка feature/gitops-foundation создана от origin/main e3ad026 после
fetch без тегов. Отчёты 5.2.2 и 5.2.3 сохранены, SHA-256 проверены до и
после switch. Локальная main не переписывалась.

## До установки

Постоянный kubeconfig ~/.kube/devops-lab-v2.yaml, context kind-devops-lab-v2.
Kubernetes v1.37.0, три Ready, HPA 2%/65%, 3/3 приложения, DNS проверен
на трёх узлах, три запроса через Gateway успешны, четыре Bound PVC.
На входе recover.py завершился на шести Pending kubelet-serving CSR.
Kubelet control-plane и worker2 после смены IP предъявляют устаревшие SAN.
Metrics Server получает данные только worker, 6 kubelet targets DOWN,
23/29 UP, alerts []. Сбой зафиксирован до установки. Не отключали TLS.
До установки Docker stats (контейнеры узлов, не сумма только Pod):
control-plane 18,49% / 985,2 MiB, worker 8,83% / 1,129 GiB,
worker2 6,46% / 753,5 MiB. Свободно для WSL около 10 GiB из 15 GiB.

Оба worker выполнили crictl pull публичного GHCR по принятому digest,
crictl inspecti подтвердил repoDigest. Без kind load. Из worker curl
к GitHub вернул 200, к /v2/ GHCR без токена — 401 (ожидаемый challenge).

## Установка и границы доступа

Выбран Argo CD v3.6.6. [Матрица совместимости](https://argo-cd.readthedocs.io/en/stable/operator-manual/installation/)
включает Kubernetes 1.37 для линейки 3.6. Официальный [chart 10.20.12](https://github.com/argoproj/argo-helm/releases/tag/argo-cd-10.20.12)
сверен с SHA-256 индекса. Два образа закреплены по digest в values.yaml,
получены через CRI на обоих worker. Установлен Helm release argocd в argocd.
Четыре постоянных Pod 1/1, 0 рестартов, один worker. Redis Secret init
завершился. Три CRD с keep, без ClusterRole и ClusterRoleBinding чарта.
Доступ к Secret внутри собственного namespace нужен основным компонентам.
Отдельная роль hook разрешает чтение argocd-redis и создание Secret в argocd.
Минимизация контура выполняется на уровне namespace и компонентов, встроенные
роли Helm внутри argocd не являются доказанным минимумом отдельных verbs.

Первый рендер выявил, что applicationSet.enabled не действует. До установки
добавлен post-renderer и replicas=0. Встроенный проект закрыт. При первом
apply Kubernetes добавил отсутствующую last-applied аннотацию default.
CI приложения, назначение целей, hooks синхронизации и Helm-релиз
devops-demo не изменялись. Application и ApplicationSet отсутствуют.
[Инструкция установки, восстановления и удаления](../../gitops/argocd/README.md).

## Проверки

| № | Итог | Фактическое основание |
|---|---|---|
| 1 | PASS | Git, fetch и сохранность двух предыдущих отчётов |
| 2 | PASS | feature/gitops-foundation от e3ad026 |
| 3 | FAIL | На старте две ошибки TLS kubelet, 23/29 targets UP. Nodes, DNS, приложение, PVC и HPA отвечают |
| 4 | PASS | Из repo-server клонирован GitHub main, GHCR TLS с проверкой имени вернул ожидаемый 401 на /v2/ |
| 5 | PASS | Оба worker crictl pull и inspecti публичного digest без импорта |
| 6 | PASS | Argo CD 3.6.6, chart 10.20.12, Redis 8.6.4-alpine, SHA-256 закреплены |
| 7 | PASS | helm lint --strict, рендер и установка, 4/4 Ready |
| 8 | PASS | У controller, server и repo-server отказ на patch Deployment и get Secret в devops-v2. Один источник и одна цель проекта, семь типов ресурсов |
| 9 | PASS | Четыре ClusterIP, NetworkPolicy. Соединение repo-server с API на 443 завершилось таймаутом, через loopback port-forward доступ есть |
| 10 | PASS | Учётные данные не записаны в исходники и отчёт |
| 11 | PASS | UI HTML, healthz, api/version 200. Без авторизации applications 401. Сессия API 200, два проекта, списки приложений, кластеров и репозиториев пусты. Встроенный Helm 4.3.3 в repo-server отрендерил восемь объектов с принятым digest |
| 12 | PASS | До и после доступны Docker stats всех узлов. Четыре Argo Pod на worker измерены через Metrics Server |
| 13 | PASS | Ухудшения относительно входного состояния не выявлено. Шесть kubelet targets остаются DOWN |
| 14 | PASS | Инструкция подготовлена. Разрушительное удаление и восстановление не проводились |

UI проверен по HTML и TLS, без интерактивного браузера. Во время закрытия
HTTPS-соединений kubectl port-forward зарегистрировал connection reset,
все ответы авторизованного API и logout получены с 200. Рендер выполнялся
через бинарник в repo-server, не через Application. Стартовый пароль не
ротировался. Нужна смена до расширения доступа. Отказ выдачи прав на
управление приложением — намеренное ограничение Foundation.

## Измерения после установки

Docker stats control-plane 16,23% / 1,207 GiB, worker 10,99% / 1,478 GiB,
worker2 6,84% / 812,6 MiB. Суммарно 33,78% → 34,06% одного CPU,
около 2,83 → 3,48 GiB (+0,65 GiB по округлённым снимкам).
Снимки включают кеш, загрузку образов и другие Pod. Прямой замер Argo CD
после стабилизации — controller 1m/30Mi, Redis 2m/5Mi, repo-server 3m/27Mi,
server 1m/49Mi. Всего 7m/111Mi. При рендере снимок показал 28m/103Mi.
Одноузловое размещение и одиночные реплики не обеспечивают HA.

Deployment сохранил UID, generation 13, 3 Ready, локальный image 2.0.0-obs.
Helm revision 4 deployed. HPA 1%/65%, DNS 3/3, HTTP 3/3 на разных Pod.
Все четыре PVC сохранили UID и Bound. Prometheus 23/29, приложение 3/3,
Traefik 2/2, lab.sre 7 ok, alerts [], Grafana 5 дашбордов, оба источника OK.
Метрики узлов control-plane и worker2 через Metrics Server по-прежнему unknown.
Подписи шести Pending CSR корректны, SAN соответствуют текущим IP,
но запросы дублируются. Не одобрялись. Требуется отдельное согласование
и повторная проверка актуальных запросов перед выдачей сертификатов.

**Статус 5.3.2 — HOLD.** До передачи управления восстановить kubelet TLS,
проверить 29/29 targets, сменить стартовый пароль, согласовать границы
доступа к devops-v2. Не запускать sync, self-heal или prune.

## 5.3.1-fix — контроль после восстановления, 22 декабря 2026

Этот раздел заменяет прежнюю оценку доступности метрик. Предыдущие
результаты оставлены как исходный замер.

### Сертификаты

Сверены имена kind-контейнеров, владелец, Docker IP, Node InternalIP и
готовность. На control-plane адрес 172.18.0.2 вместо SAN 172.18.0.5,
на worker2 адрес 172.18.0.4 вместо SAN 172.18.0.2. У worker адрес
172.18.0.6 совпадает, выдача сертификата не требовалась.

Проверены восемь Pending. Для каждого подтверждены подпись PKCS#10,
ключ EC 256 бит, signerName kubernetes.io/kubelet-serving, группа
system:nodes, username и CN system:node:<имя соответствующего узла>,
O=system:nodes, единственное расширение SAN с точными DNS-именем ноды
и InternalIP. Usages — digital signature и server auth. Выбраны последние
по creationTimestamp только для двух узлов с неверным сертификатом.
Повторная проверка и PUT approval с UID и resourceVersion. Выданы

| Узел | CSR | Создан UTC | Результат |
|---|---|---|---|
| devops-lab-v2-worker2 | csr-kcczq | 09:20:23 | Approved,Issued, новый SAN подтверждён |
| devops-lab-v2-control-plane | csr-7hhzk | 09:20:24 | Approved,Issued, новый SAN подтверждён |

Первый precheck прервался до записи, поскольку openssl x509 -checkip
возвращает 1 при несовпадении IP. Перед повтором проверены одновременно
код и диагностическое сообщение. TLS и системные настройки не менялись.
Шесть прежних запросов не одобрены и не удалены. Стандартный recover.py
останавливается при любом Pending и требует совпадения всего набора для
--approve-serving. Не передавать все имена при наличии дубликатов.
Здесь использованы адресная процедура и функции preflight и health отдельно.

### Результаты

| Проверка | Результат |
|---|---|
| kubectl top nodes / top pods -A | PASS, 3 узла и 34 Pod, совпадает с 34 Running |
| Prometheus | PASS, 23 → 28 → 29/29 UP. На промежуточном scrape оставался старый TLS результат control-plane |
| kubelet | PASS, 3 → 9 UP. По три /metrics, /metrics/cadvisor и /metrics/probes |
| DNS, Gateway, приложение | PASS, Service IP подтверждён с трёх узлов, GET / 3/3 на разных репликах, внешний /metrics 404 |
| Deployment и HPA | PASS, UID и generation 13 сохранены, 3 Ready, CPU 1% / 65%, локальный образ 2.0.0-obs |
| Grafana и Loki | PASS, 5 дашбордов, 24 панели, оба datasource OK |
| Правила и доставка | 7/7 lab.sre ok, alerts пусты, один Alertmanager активен. Уведомления не инициировались |
| PVC | PASS, 4 Bound с теми же UID до установки, до и после исправления |
| История | PASS для доступности старых записей. Непрерывность не подтверждена |
| Argo CD | PASS, 4/4 Ready, нет Application и ApplicationSet, делегирования не было |

Prometheus вернул значения sum(up) и метрик приложения с 03:07 UTC.
Loki вернул более ранние HTTP-записи приложения (03:08) и Traefik
(03:07), по пять в ограниченной выборке. В пределах 12 часов между
04:33 и 08:38 UTC у sum(up) разрыв на сетке в минуту. Это предшествует
выдаче сертификатов. Причина паузы и полнота всех рядов не установлены.
Наличие старых данных не равно проверке резервной копии.

### Почему Alertmanager не предупредил

В monitoring/values.yaml defaultRules.create=false. В API только lab.sre.
В monitoring/alerts.yaml NodeNotReady проверяет условие Ready, которое
оставалось истинным у трёх узлов на краях 40-минутной выборки. При этом
sum(up{job="kubelet"}) изменился с 3 до 9, а sum(up{namespace="devops-v2"})
оставался 3. ApplicationDown проверяет приложение, а не kubelet.
Остальные пять правил также не охватывают потерю scrape. Alertmanager
маршрутизирует уже сформированные алерты и не проверяет targets сам.

Рекомендация для отдельного изменения — warning KubeletTargetDown
на up{job="kubelet"} == 0 в течение 3 минут с группировкой по узлу
и metrics_path. Отдельно выявлять исчезновение из discovery сравнением
count(up{job="kubelet"}) с 3 * count(max by(node) (kube_node_info))
и absent(up{job="kubelet"}). Коэффициент 3 относится к этой лаборатории.
Добавить promtool-тесты краткого сбоя, исчезновения рядов и восстановления,
пересмотреть проверку ровно семи правил в check.py. Для остановки самой
WSL нужен внешний контроль. Правила и маршруты не изменялись.

### Ревью ограничений Foundation

Проверены bash -n, install.sh, check.sh, post-render, оба проекта,
values и NetworkPolicy. Установка не повторялась. default закрыт,
devops-lab ограничен одним репозиторием, devops-v2 и семью типами
namespaced ресурсов. Ограничение repo не ограничивает путь или ветку.
Локальная цель отключена. У controller, server и repo-server отклонены
patch Deployment и get Secret в devops-v2. Внутри argocd сохраняются
существенные права контроллера на CR и чтение Secret. AppProject не заменяет RBAC.
NetworkPolicy действует на ingress, разрешает 6379 и 8081 всем Pod
своего namespace, не фильтрует egress и не заменяет RBAC port-forward.
Все компоненты по одной реплике на worker. Нет HA. Не проверялись
потеря узла, полное восстановление, удаление, откат и повторная установка.
check.sh проверяет прямой рендер текущего main, не реальный sync.
install.sh повторно применяет политики и проекты, не предназначен для
эксплуатации после создания Application. При bootstrap начальный Secret
нельзя считать постоянным источником пароля.

### План передачи управления 5.3.2 — только проект

1. До изменений восстановить полную наблюдаемость, закрыть вопрос admin,
   согласовать окно и ответственного. Зафиксировать UID, HPA, Service IP,
   EndpointSlice, Gateway, Pod и метрики. В защищённом хранилище вне Git
   сохранить helm history, get values, get manifest и живое состояние.
2. Подготовить ревью Git-ревизии, того же chart, releaseName devops-demo
   и namespace devops-v2. Зафиксировать прежние имена, селекторы, метки,
   timeout, probes, PDB и NetworkPolicy. Сохранить HPA и отсутствие
   spec.replicas в Deployment. Не менять тег и контроллер одновременно.
   Если исходный локальный тег не подходит, сначала отдельно согласовать
   и проверить переход на подписанный digest. Не обходить ограничения chart.
3. Заморозить все Helm writers, включая monitoring/scripts/install.sh,
   bootstrap и rollout/rollback в scripts/k8s/verify.py. Не выполнять
   helm uninstall. Оставить историю релиза как резерв, запретить параллельные записи.
4. После отдельного разрешения выдать только необходимые namespaced права
   контроллеру, настроить scoped destination и проверить can-i. Не выдавать
   cluster-admin и доступ к Secret релиза. Использовать annotation tracking.
   Создать только manual Application без автоматизации, prune и каскадного
   финализатора. Исключить изменение replicas при включённом HPA.
5. Сравнить рендер и live diff, включая Helm ownership, неизменяемые поля и
   исключения HPA. Остановиться при delete, replace, force или пересоздании.
   После ревью выполнить первый manual sync без prune. Сверить UID,
   доступность, HPA, маршрутизацию и все targets.
6. При ошибке остановить операции Argo, снять права записи, сохранить объекты,
   вернуться к последней одобренной ревизии и единственному Helm writer
   только после явного подтверждения. Не удалять Application каскадно.
   После стабильного перехода использовать Git revert. Автоматизацию,
   self-heal и удаление рассматривать раздельно позднее. Ничего из плана
   в 5.3.1-fix не выполнялось.

### Контрольная точка

Повторно подтверждены 29/29 UP и 9/9 kubelet. Ротация Argo CD admin
ожидает согласования хранилища. Пароль не изменён, начальный Secret
сохранён. После согласования обеспечить защищённое хранение, смену
по проверенному TLS, повторный вход с сохранённым значением, проверку
отказа старого пароля и только затем вывод начального Secret из эксплуатации.
Статус 5.3.2 остаётся HOLD. Изменений прав, sync, prune и Git-операций
записи не было.

### Завершение 5.3.1

Установка и восстановление приняты. Хранилище выбрано пользователем —
личный менеджер паролей. Для смены подготовлен локальный клиент WSL
с временным port-forward на 127.0.0.1 и проверкой TLS localhost по
сертификату сервера из Kubernetes. Проверка /api/version успешна.
**Итог 5.3.1 — PASS.** До 10:13 UTC начальный пароль ещё действовал,
поэтому удаление Secret было отложено. После ручной смены 22.12.2026
в kind-devops-lab-v2, namespace argocd, подтверждены следующие результаты.

- 10:15:33 UTC — обновлён admin.passwordMtime.
- 10:15:36 UTC — Create и GetUserInfo завершились с OK, затем сессия
  закрыта. Других локальных аккаунтов не настроено.
- Повторный вход с начальным паролем отклонён, HTTP 401 Invalid username or password.
- После сверки UID и resourceVersion удалён только argocd-initial-admin-secret.
  Повторное чтение подтвердило отсутствие объекта и сохранность argocd-secret.
- Gitleaks и git diff --check пройдены. Приложение остаётся под управлением
  Helm. 5.3.2 — HOLD.

#### Технический долг

- После перезапуска WSL адреса kind могут измениться. Сверять InternalIP
  и SAN обслуживающего сертификата до диагностики потери kubelet targets.
- recover.py нуждается в безопасном выборе актуального CSR среди дубликатов.
  Проверять подпись, идентичность и адреса узла, при неоднозначности останавливаться.
- Нужны отдельные предупреждения о неуспешном scrape и исчезновении
  ожидаемых targets из discovery, включая kubelet.
- Внешней проверки WSL нет. При остановке всей среды локальный Alertmanager
  тоже недоступен. Нужен независимый контроль доступности.
- Один хост и одиночные компоненты Argo CD ограничивают HA. Проверить
  восстановление из чистого окружения отдельно.
- NetworkPolicy не гарантирует ограничение исходящего трафика по имени
  публичного Git-сервера. Проверить изоляцию и отрицательные сценарии
  до расширения доступа контроллера.
