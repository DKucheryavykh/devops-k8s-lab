# Argo CD Foundation

Установщик предназначен для пустой Foundation в devops-lab-v2. После передачи используйте только проверку.
Нужны Bash, Python 3 с PyYAML, Helm 3, kubectl, curl, tar, base64 и sha256sum.
Для проверки kind и CRI нужен Docker. Запускать из корня проекта.

## Действующая установка

Из корня проекта запустите `bash gitops/argocd/check.sh`. Режим adopted
проверяет локальную цель, проекты, spec Application из Git, ревизию, восемь
Synced-объектов, фактические Role и RoleBinding, положительные и отрицательные
проверки доступа, TLS и анонимный отказ API. Ошибка доступа к API не считается
подтверждением запрета. Для проверок нужны права чтения конфигурации,
регистрации и impersonation. Используется постоянный kubeconfig.
Не запускайте install.sh для приведения уже принятой установки к Git.
Отдельная диагностика `bash gitops/argocd/check.sh adopted --network`
проверяет TLS GHCR и рендер закреплённой ревизии в краткоживущем
каталоге repo-server. Требует exec и доступа к GitHub. По умолчанию выключена.

## Установка только с нуля

```bash
export KUBECONFIG="$HOME/.kube/devops-lab-v2.yaml"
ctx=kind-devops-lab-v2
kubectl --context "$ctx" get nodes
kubectl --context "$ctx" top nodes
kubectl --context "$ctx" get csr
kubectl --context "$ctx" -n monitoring get pvc
helm --kube-context "$ctx" list -A
bash gitops/argocd/install.sh
bash gitops/argocd/check.sh empty
```

Сначала устраните имеющиеся проблемы TLS kubelet по процедуре восстановления
в корневом README. Не используйте пропуск проверки сертификатов. Для
загрузки чарта curl использует proxy-переменные текущей сессии. Узлы
kind и repo-server выходят в сеть самостоятельно. Параметры прокси WSL
в Pod не копируются. В этом кластере прямой доступ с узлов и Pod проверен.

Установщик проверяет состав узлов, владельцев namespace и CRD, отсутствие
Application и ApplicationSet. Использует chart 10.20.12 с SHA-256,
проверяет рендер, создаёт namespace и ограничение ingress до запуска Helm.
Три CRD кластерные. Роли компонентов ограничены argocd. В этой версии чарта
нет переключателя applicationSet.enabled. Post-renderer исключает Deployment,
Service, служебную учётную запись и RBAC ApplicationSet. CRD остаётся.
Не запускайте helm upgrade без post-renderer. Реплики также заданы как 0.
При смене версии перепроверьте пути шаблонов, состав ресурсов и digest образов.

До запуска Helm установщик выполняет registration.py prepare. В пустом
namespace создаётся стандартный объект регистрации Argo CD через stdin.
Он содержит только имя devops-v2-local, адрес https://kubernetes.default.svc,
project devops-lab, namespaces devops-v2, clusterResources=false и config={}.
Используется встроенный ServiceAccount. Никогда не передавайте токен.
Регистрация не принадлежит Helm. Проверка читает выборку с меткой cluster
и требует ровно одну точную запись. При отказе API, лишнем поле или
несовпадении остановитесь. Не перезаписывайте существующую регистрацию.
При прерванной первичной установке повтор возможен с той же проверенной
записью и без Application. Операторы должны исключить параллельные записи.

Только после проверки регистрации Helm включает cluster.inClusterEnabled
и resource.respectRBAC=strict. При наличии записи для локального URL Argo CD
использует её вместо встроенной цели. Не устанавливайте chart напрямую
с этими values и не удаляйте регистрацию при включённой цели. При потере
записи возможен возврат к встроенной цели. В таком инциденте остановите
изменения и согласуйте отключение локальной цели до восстановления.
Отдельные ограничения AppProject и Kubernetes RBAC остаются обязательными.

После установки projects.yaml закрывает default и ограничивает devops-lab.
Проект ограничивает репозиторий, но не путь и ветку. Права выдаются
отдельно по [процедуре передачи](../devops-v2/README.md). Установка не
создаёт Application и не выполняет Sync. Проверка empty ожидает отсутствие
Application и прав на приложение. Не используйте её после передачи.

## Локальный доступ

```bash
export KUBECONFIG="$HOME/.kube/devops-lab-v2.yaml"
ctx=kind-devops-lab-v2
kubectl --context "$ctx" -n argocd port-forward --address=127.0.0.1 svc/argocd-server 18443:443
```

Во втором терминале получите только публичный сертификат через доверенный
API и проверьте имя localhost. После ротации повторите получение.

```bash
export KUBECONFIG="$HOME/.kube/devops-lab-v2.yaml"
cert=$(mktemp)
kubectl --context kind-devops-lab-v2 -n argocd get secret argocd-secret \
  -o 'jsonpath={.data.tls\.crt}' | base64 -d > "$cert"
curl --noproxy '*' --cacert "$cert" --resolve localhost:18443:127.0.0.1 https://localhost:18443/api/version
```

UI доступен по https://localhost:18443 в течение работы port-forward.
Для браузера используйте отдельный профиль с доверием к проверенному
сертификату. Не принимайте исключение TLS. Начальная учётная запись
admin предназначена для настройки. Перенесите начальный пароль из
argocd-initial-admin-secret в менеджер секретов защищённым способом,
смените его и после проверки входа выведите начальный Secret из эксплуатации
в согласованное окно. Не передавайте данные через аргументы CLI и отчёты.
Для обычной работы предпочтительны отдельные учётные записи.
NetworkPolicy блокирует вход на UI из сети Pod. Доступ port-forward
контролируется Kubernetes RBAC. Egress для Git, DNS и API не ограничен.

## Восстановление

После старта WSL проверьте Docker, адреса узлов, CSR и inotify по
[процедуре восстановления](../../docs/audit/stage-4-recovery.md).
Проверьте helm status argocd -n argocd, Pod и события в namespace,
затем check.sh. Для существующего релиза сначала проверьте историю
Helm и причину сбоя. Повтор install.sh разрешён только в режиме Foundation
без приложений. Если релиз pending, не удаляйте записи Helm. Проверьте
состояние предыдущей операции, Redis bootstrap Job, доступ к registry и
ресурсы. При аварии обновления откат возможен только на известную рабочую
ревизию этого релиза. Не заменяйте сохранённые credentials автоматически.
Redis здесь служит кэшем без PVC. Восстанавливать проекты из projects.yaml
можно только после сверки, что они всё ещё в режиме Foundation.

## Удаление только Foundation

Остановка не тестировалась. До удаления убедитесь, что Application и
ApplicationSet отсутствуют во всех namespace и проекты не используются.
При наличии объектов остановитесь. Проверьте владельца релиза и CRD.
Команды предназначены только для отдельно согласованного демонтажа.

```bash
export KUBECONFIG="$HOME/.kube/devops-lab-v2.yaml"
ctx=kind-devops-lab-v2
kubectl --context "$ctx" get applications.argoproj.io,applicationsets.argoproj.io -A
kubectl --context "$ctx" -n argocd get appprojects.argoproj.io
helm --kube-context "$ctx" -n argocd status argocd
# Только после проверки пустого списка приложений и границ удаления
helm --kube-context "$ctx" -n argocd uninstall argocd --wait --timeout 5m
```

Namespace, NetworkPolicy, AppProject, CRD с keep и часть hook-объектов
могут остаться. Для полного удаления после инвентаризации согласуйте
отдельную очистку только объектов Foundation. Не удаляйте CRD, namespace
или PVC автоматически. Не используйте helm uninstall devops-demo.
