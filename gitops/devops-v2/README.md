# Передача devops-demo

Действующий devops-demo уже передан. Ниже порядок для новой установки. Не применять каталог целиком.
Chart берётся из опубликованного SHA в application.yaml. При изменении
ревизии сначала проверить CI, происхождение образа, diff и одобрение.
Изменение файла Application в Git само по себе не обновляет объект в кластере.

1. На kind-devops-lab-v2 заморозить Helm writers приложения, включая старые
   копии установщиков и сценарии rollout/rollback. Сохранить
   вне Git revision, values, manifest, список UID и ClusterIP. Подтвердить
   доступность образов на обоих workers, HPA и 29/29 targets.
2. Проверить регистрацию, созданную установщиком Foundation с ограничением
   namespaces=devops-v2, clusterResources=false, проектом devops-lab и
   in-cluster service account. Не сохранять Secret в Git. Не включать
   неограниченную встроенную цель параллельно. Проверить доступность
   discovery и отсутствие ошибок list/watch. Проверить resource.respectRBAC=strict. Не выдавать cluster-admin.
3. Применить только read.yaml, затем application.yaml. Проверить отсутствие
   write и доступа к Secrets, проверить Application conditions, manifests
   и diff в Argo CD. Восемь существующих объектов, ни одного удаления.
   Допустимы tracking и last-applied, а также image и imagePullPolicy.
   При другом diff или запросе лишних прав остановиться. Отдельные
   Gateway и ServiceMonitor остаются за пределами приложения.
4. Перед ручной синхронизацией запустить непрерывные запросы через Gateway.
   Только с разрешения применить patch.yaml. Через kubectl auth can-i
   с impersonation system:serviceaccount:argocd:argocd-application-controller
   проверить get/list/watch и patch по каждому имени. Проверить запрет
   patch посторонних объектов, delete, create, работы с Secret и записи
   в другие namespaces. Не выполнять тестовые записи.
5. Выполнить один Manual Sync без prune, force и replace. При ошибке
   остановиться. Не расширять права автоматически. Проверить Synced/Healthy,
   фактический digest и imageID, UID, selectors, IP, HPA и targets.
   Учитывать время, ошибки, p50/p95/p99 от начала до стабилизации.
6. Оставить Helm revision 4 как резерв. Запретить ручные helm upgrade.
   Для последующих версий менять проверенные SHA и digest через PR,
   обновлять объект Application после ревью и выполнять manual sync.
   Для возврата использовать Git revert, затем тот же процесс ревью.
   При аварийном возврате к Helm остановить операции и отозвать binding
   devops-demo-adopt до возврата исходного образа. Проверить dry-run и
   фактический diff с revision 4 по плану docs/audit/stage-5-3-2.md.
   Не выполнять uninstall и каскадное удаление.

## Действующая установка

Единственный штатный оператор devops-demo — Argo CD. Проверка после
передачи — `bash gitops/argocd/check.sh`. Изменения приложения проходят
PR и согласованный Manual Sync. Ошибка API, пропажа tracking-id или
Application не означают возврат к Helm. Встроенного обхода защиты нет.

Аварийный возврат требует отдельного явного согласования. Сначала
заморозить GitOps-операции, проверить отсутствие текущей операции
и автоматизации. Сохранить UID, состояние трафика, HPA и манифест.
После согласования отозвать привязку devops-demo-adopt и любые иные
права записи. Проверить через impersonation ServiceAccount контроллера,
что patch, update, create, delete запрещены на каждом управляемом типе
и имени. Требовать явное no, прервать процедуру при ошибке API.
Только после документирования результата назначить единственного
оператора Helm, проверить revision 4, наличие образа и адресный diff,
согласовать конкретное действие и окно отката. Не удалять Application,
историю или PVC. После восстановления сверить доступность, UID, IP,
HPA и мониторинг. Возврат Argo CD требует нового согласования.
