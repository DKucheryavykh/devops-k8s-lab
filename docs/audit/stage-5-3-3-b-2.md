# 5.3.3.B.2 — разделение владения и проверка релизов

feature/gitops-hardening. Сверка с B.1 выполняется по SHA-256 отчётов.
Исходные результаты B.1 сохранены отдельно. 10 GiB памяти доступно,
12 CPU, inotify 512. Временный кластер devops-lab-policy-test, один узел.
Публичный тег merge 502f4ee указывает на тот же digest A. Для испытаний
нужен отдельный тестовый манифест B. В рабочем контуре никаких изменений.

## Контрольная точка
После очистки /tmp восстановлен отдельный kubeconfig. Узел v1.37.0 Ready.
Восемь объектов OutOfSync до adoption, Deployment 3/3. В каждой фазе
15 разрешённых операций и 45 нарушений. Warn дал 45 предупреждений,
Deny отклонил 45. Исправлены две некорректные пробы status для HTTPRoute
и Deployment. HPA без Metrics Server не получал CPU.

## Итог — CONDITIONAL PASS

Только devops-lab-policy-test. Основные кластеры, рабочие Application,
targetRevision, digest и права не менялись. Исторические отчёты 5.2.2,
5.2.3, 5.3.2 и B.1 совпали с сохранёнными SHA-256. Commit и push отсутствуют.

| Критерий | Итог | Доказательство |
|---|---|---|
| CEL | PASS | 60/60 Warn и 60/60 Deny, включая 12 смешанных запретов с разрешённым образом |
| Deployment | PASS с ограничением | 72 сравнения по OpenAPI v1.37.0. Strategy, labels, лишние annotations, SA, секреты и securityContext блокируются. Selector Deployment сравнивается статически, отдельно runtime проверен selector Service |
| HTTPRoute, HPA, PDB | PASS | изменение spec запрещено, status и scale разрешены в server dry-run. Фактический HPA 1%/65%, 3 реплики |
| Helm и RBAC | PASS | полное равенство объектов, 3 + 5 = 8, пересечение 0. can-i patch для controller дал 5 yes и 3 no |
| Argo CD | PASS для Sync | 5 Succeeded, Synced, 8/8 UID неизменны на каждом шаге, минимум 3 Ready после каждого rollout |
| Healthy | NOT TESTED в полном стеке | Progressing из-за HTTPRoute без родительского Gateway и контроллера. Статус искусственно не менялся |
| Обновление и возврат PodSpec | PASS | ReplicaSet 68bd5c6c77 → 84994646f5 → 68bd5c6c77 |
| Независимое подтверждение A через imageID | FAIL | CRI показывал B даже после возврата на A |
| Trivy кандидат | PASS | 11/11 файлов, 13 LOW, 17 MEDIUM, 0 HIGH/CRITICAL |
| Trivy текущая роль | FAIL | те же 11/11, дополнительно два HIGH KSV-0056, код 1 |
| Локальные проверки | PASS | kubeconform 16/16 без пропусков, helm lint strict, Ruff lint/format, bash -n, git diff --check |

## Испытание

Argo CD 3.6.6, chart 10.20.12. Внутренний HTTPS Helm repo charts.default.svc
на 8443, chart devops-demo 0.2.0. Тестовый источник заменял Git только
на стенде. Metrics Server 0.9.2 с отдельным serving CA и доверенным
сертификатом kubelet по Hostname. Первые 20 с readiness истекли,
позднее top nodes показал 204m и 1330 MiB. До первого Sync исправлено
чтение отсутствующей metadata.annotations во временном драйвере.

| Manual Sync без prune | Tracking Argo | Секунды monotonic, включая проверки |
|---|---:|---:|
| combined A | 8 | 9,18 |
| application A | 5 | 9,85 |
| application B | 5 | 29,40 |
| application A | 5 | 29,40 |
| combined A | 8 | 11,06 |

A sha256:9695d2ddf52feedf3aaac891e25ddaf0a473047aff3e4e7df2f1d907fd5a2dfc
B sha256:729b9406a044fbd2f7d22df5f5d78be3d7434541929662085e682cda4b82b2fc

B — неподписанная тестовая копия с иной аннотацией OCI manifest.
Общий config ID sha256:9bd4fc26967a9d5f9fe3c411bc7777ffee7415500c43dad258e709d0514d9f15.
По три CRI inspect после обоих rollout вернули один imageRef B.
Перед переносом нужны два различных config ID и сверка фактических
imageID с каждым релизом. Проверка не доказывает смену исполняемого кода,
Git revert, доступность Gateway или отсутствие кратких сбоев.
Временный кластер оставлен для диагностики, отдельный kubeconfig в /tmp
может исчезнуть после перезапуска. Не использовать для постоянного хранения.

## Проверенный порядок разделения и план переноса после согласования

1. Снять UID, spec, ClusterIP, tracking, RBAC и revision. Проверить
   здоровье, отсутствие drift и других писателей. Остановить sync на время
   смены владельца. Сравнить combined с объединением двух render.
2. В Warn проверить реальные UPDATE. Перед Deny проверить оба подписанных
   digest и сохранить предыдущий в allowlist до конца окна rollback.
   CEL проверяет строку, подписи подтверждать отдельно. Пересмотреть
   новые поля при любом обновлении API. Защита UPDATE не предотвращает DELETE.
3. Заменить роль кандидатом, проверить can-i. С проверкой resourceVersion
   снять tracking-id с Service и двух NetworkPolicy, пометить lab.dev/owner=platform.
   Platform применяет только ownership=platform отдельной согласованной
   операцией администратора после diff, без постоянной новой роли.
4. В проверенной Git revision задать ownership=application. Hard refresh,
   ожидать ровно пять объектов без requiresPruning и ошибок, затем Manual
   Sync с RespectIgnoreDifferences и FailOnSharedResource. Сверить UID,
   HPA, маршруты, targets и трафик. При отклонении остановиться.
5. Обратная передача испытана только на стенде. Заморозить обоих писателей,
   убрать метку владельца, согласовать возврат прежней роли и её HIGH,
   вернуть combined, refresh и Manual Sync без prune. Проверить tracking 8/8.
   В основном кластере такой возврат требует отдельного решения по риску.
6. После устранения HIGH в фактическом дереве добавить в CI вызов
   bash scripts/ci/gitops-scan.sh без candidate. Использовать security.lock,
   Trivy 0.77.0, SHA-256 chart, post-render и приватный временный каталог.
   Проверяются 32 объекта Foundation без заполненного Secret, наличие
   результатов на каждый файл и прежний policy.py. Число файлов не гарантирует
   проверку каждого поля CRD. Подсчёт включает две копии кандидатной роли
   в прогнозе. Текущий gate не менялся. Не добавлены ignore.
   Полный freeze spec требует согласования при плановой смене сети,
   параметров HPA и PDB. Удалённые ресурсы patch не восстановит.

## Файлы B.2

- helm/devops-demo/values.yaml и templates/{availability,configmap,deployment,networkpolicy,route,service,validate}.yaml
- gitops/admission/{README.md,bindings.yaml,policies.yaml}, gitops/candidate/patch.yaml
- scripts/k8s/policy_test.py, scripts/policy/{fields.py,fixture.py,split.py,test_foundation.sh}
- scripts/ci/gitops-scan.sh и данный отчёт. Файлы B.1 частично остаются untracked.

Gitleaks dir с полной редакцией — PASS, no leaks found.
