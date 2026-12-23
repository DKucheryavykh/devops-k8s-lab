# 5.3.3.B.2-fix — PASS

Только devops-lab-policy-test. Два локальных неподписанных OCI fixture с разным Cmd,
задающим APP_MESSAGE перед exec Gunicorn. Слои приложения одинаковы.
Тестовая политика допускала исходный digest и два новых. В Git allowlist не менялся.

| Manual Sync | Время с проверками, с | ReplicaSet suffix | HTTP на каждом Pod | imageID и CRI |
|---|---:|---|---|---|
| Исходный → A | 31,18 | b968bd867 | B2-fix-A | 3/3 |
| A → B | 30,99 | 7ccd84c78c | B2-fix-B | 3/3 |
| B → A | 28,98 | b968bd867 | B2-fix-A | 3/3 |

На каждом шаге Succeeded, Synced, rollout завершён, 8/8 UID совпали
с исходным snapshot. Для всех девяти проверок Pod imageID и crictl inspect
status.imageRef совпали с repository@manifest digest, status.imageId с config ID.
Прямой GET / каждого Pod подтвердил hostname и ожидаемое сообщение.

| Образ | Manifest digest | Config ID |
|---|---|---|
| A | sha256:356ec542a3b95ddcb7865876076aa1314037a49f7bac459842f9a14df9830d8f | sha256:d315436a2452d2cd34e46fdc21cb6b6e9209964d79b716b7cb465c764484fa15 |
| B | sha256:a397746d5e04b407708386c3e154b5401fadd41621f3da88a8e7cc4041efa88a | sha256:f05a443e1fff57ec0cb110321745bdb255a61e731a4e805552392a0dcfd5747c |

Непрерывная выборка GET / с узла через ClusterIP до, во время и после
переходов за 105.99 с по монотонным часам.
HTTP 200 — 267/267, ошибок и таймаутов 0. Пауза 250 мс между
запросами, таймаут 2 с. Короткие сбои между пробами не исключены.

Стенд оставлен на тестовом A в combined. Как и в B.2, Health Progressing
без Gateway controller. Внешний путь, подпись и production-релиз не проверялись.
Основные кластеры не менялись. CEL-матрица, RBAC и Trivy не повторялись.
