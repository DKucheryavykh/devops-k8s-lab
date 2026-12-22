# Argo CD Foundation

Сценарий предназначен только для devops-lab-v2 до передачи приложения.
Нужны Bash, Python 3, Helm 3, kubectl, curl, tar, base64 и sha256sum.
Для проверки kind и CRI нужен Docker. Запускать из корня проекта.

## Установка

```bash
export KUBECONFIG="$HOME/.kube/devops-lab-v2.yaml"
ctx=kind-devops-lab-v2
kubectl --context "$ctx" get nodes
kubectl --context "$ctx" top nodes
kubectl --context "$ctx" get csr
kubectl --context "$ctx" -n monitoring get pvc
helm --kube-context "$ctx" list -A
bash gitops/argocd/install.sh
bash gitops/argocd/check.sh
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

Контроллер не имеет доступа к devops-v2, локальная цель отключена,
встроенный default закрыт. AppProject devops-lab задаёт границы будущей
доставки и не выдаёт полномочий Kubernetes. Источник ограничен репозиторием,
но не веткой или каталогом. Пользовательская роль lab-reader никому не
назначена. Не добавляйте Application на этом этапе. Проверка клонирует
текущий main внутри repo-server, запускает helm template и удаляет созданный
временный каталог. Рендер не применяется.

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
