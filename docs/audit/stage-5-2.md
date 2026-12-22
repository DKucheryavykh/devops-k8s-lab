# Этап 5.2. Контейнеры и безопасность цепочки поставки

## Контрольная точка

Ветка feature/devops-lab-v2. Проверены diff, status, новые файлы и индекс.
validate.sh прошёл, 13 passed за 1,95 с, 92,42%, 43/43 схемы, семь правил.
recover.py без режима одобрения вернул PASS v2. Все 29 targets UP,
alerts [], пять дашбордов. Выполнены три GET без изменений workloads.
Gitleaks проверил 14 коммитов и индекс без утечек. Коммит 5.1
3896a5b «feat: implement automated CI validation and quality gates».
Git identity взята из предыдущего коммита только для одного вызова.

## Сборка

Buildx --no-cache, linux/amd64, OCI, базовый digest сохранён.
Манифест sha256:004ca8d0696fdff324b329a256e62e86e19f42403bd6daa18a7fafc49cff9770.
Пробный импорт regctl в локальный ocidir сохранил digest. Удалённой публикации нет.

## Первичная диагностика сканеров

Первая попытка загрузки Trivy DB с mirror.gcr.io оборвалась unexpected EOF.
Оба пробных скана с отсутствующей БД завершились ошибкой. Явная загрузка
ghcr.io/aquasecurity/trivy-db:2 через SOCKS5h прошла. UpdatedAt 2026-12-22
01:12:17 UTC. Trivy 0.77.0 не принял OCI tar через --input, для дальнейшей
проверки используется извлечённый OCI layout. Обнаружено 87 Debian и 10
Python-компонентов. Первый образ содержал 51 HIGH без исправления, 73 MEDIUM,
68 LOW и 19 UNKNOWN без исправления, а также 5 MEDIUM и 1 LOW с исправлением
для pip 25.0.1. Первый вызов pip-audit только на requirements-ci.txt
прочитал 3 зависимости, поэтому проверка будет охватывать каждый lock явно.

KSV-0041 CRITICAL выявил secrets в ClusterRole lab-gateway-local.
Привязки уже ограничены двумя namespace, однако ClusterRole можно ошибочно
переиспользовать глобально. В исходниках доступ к secrets выделяется
в отдельные Role и RoleBinding двух namespace без изменения работающего
кластера. При подготовке первой выборки выявлено совпадение имён edge.yaml.
Итоговая проверка сохраняет раздельные каталоги.

## Секреты и зависимости

Gitleaks 8.30.1, git --all HEAD и dir. На чистом коде код 0, случайно
созданный синтетический токен в отдельном каталоге дал код 1. Скрипт
подавляет вывод находок, не загружает отчёт со значениями и блокирует
shallow clone. PR проверяется с историей merge HEAD и доступных refs.
pip-audit 2.10.1 проверил четыре набора по отдельности с проверкой списка
версий в JSON (9 runtime, 5 test, 3 CI, 30 инструментов аудита). Уязвимостей
по данным сервиса не обнаружено. Django 2.2.0 в искусственном requirements.txt
вне репозитория не устанавливался. Trivy вернул ожидаемый код 42.

## Укрепление и повторная сборка

В Dockerfile после pip check удаляется pip из объединённой файловой системы.
В базовых слоях он остаётся. Образ пересобран без кэша RUN, WORKDIR
BuildKit пометил CACHED. Digest итогового linux/amd64 манифеста
sha256:4cbe82e71473cf9884f7398de7357d0c1760ed8c02d44b96363b3a0051ed6998.
Первая попытка smoke по config ID не нашла образ в хранилище Docker 29.
После проверки OCI manifest, config и всех layer digest запуск по manifest
ID успешен. В скрипте предусмотрен config ID для классического хранилища.
UID/GID 10001, root ro, CapEff/Prm/Bnd/Amb нулевые, NoNewPrivs=1.
HTTP 200 на /health, /ready, / и /metrics. Счётчик найден.
Импорт итогового архива через regctl в ocidir сохранил тот же digest.

## Итоговое сканирование

Проверены OCI layout и файлы проекта, Dockerfile, Helm render и отдельные
Kubernetes YAML. Trivy fs не нашёл CVE в обнаруженном app/requirements.txt.
Полнота остальных Python-наборов контролируется pip-audit. Образ содержит
211 записей пакет/уязвимость без известной исправленной версии (51 HIGH,
73 MEDIUM, 68 LOW, 19 UNKNOWN). CRITICAL нет. После удаления pip шесть
исправимых записей исчезли. Это не означает отсутствие риска.
В конфигурациях 3 LOW и 4 MEDIUM. KSV-0113 отмечает оставшееся чтение
Secret в двух namespace, KSV-0021 и KSV-0125 касаются Loki и Alloy,
KSV-0110 относится к рендеру без metadata.namespace у Deployment.
CycloneDX содержит 87 пакетов Debian и все 9 зависимостей Python.

## Доставка

В validate нет registry credentials, OIDC или permissions записи.
Отчёты сканеров, pip-audit и CycloneDX хранятся 14 дней, проверенный OCI
архив main — 1 день. Digest передаётся как job output независимо от архива.
Publish загружает архив своего запуска, повторно сверяет manifest digest
в локальном OCI-хранилище, копирует его в GHCR без сборки, проверяет тег,
подписывает digest и проверяет Cosign. GitHub attest генерирует provenance
для этого же subject. Только publish получает id-token и attestations write.
Ручной release разрешён на main и продвигает SHA текущего коммита после
проверки подписи, provenance и отсутствия указанного стабильного SemVer.
Тега latest в workflow нет. Для Helm разрешены локальные теги с Never
либо digest. Ни одной операции изменения кластера не выполнялось.

## Матрица приёмки

| Проверка | Результат | Основание |
|---|---|---|
| Gitleaks | PASS | История и дерево чистые, синтетический секрет блокирован |
| Ruff, pytest, coverage | PASS | 16 файлов, 13 тестов за 2,11 с, 92,42% |
| Compose, Helm, схемы | PASS | 47/47, digest отрендерен, внешний latest отклонён |
| Promtool, Actionlint | PASS | 7 правил, unit-тесты и workflow |
| Trivy filesystem, image, config | PASS с находками | 211 уязвимых пар пакет/CVE, 15 разных HIGH, 7 замечаний конфигурации |
| pip-audit | PASS | 4 набора, включая собственные зависимости сканера |
| Негативные проверки | PASS | Django 2.2.0 дал 6 CRITICAL и 16 HIGH с исправлением, policy.py код 1, исходный KSV-0041 блокирован |
| Пороговая политика | PASS | HIGH без fix разрешён, HIGH с fix и CRITICAL без fix блокируются |
| Чистая сборка, smoke и SBOM | PASS | Четыре HTTP 200, 96 пакетов, сверка digest |
| Подмена манифеста | PASS | Временный повреждённый blob отклонён с Blob mismatch |
| Локальная цепочка | PASS | Проверки выполнены по шагам на одном итоговом OCI-архиве |
| GitHub Actions и загрузка artifacts | NOT TESTED | Нет push |
| GHCR, release, OIDC, подпись и provenance | NOT TESTED | Удалённых операций нет |
| Применение RBAC и Helm | NOT TESTED | Только локальная валидация, workloads не изменялись |

Первый синтетический JSON проверки порогов был неполным (не было Target)
и отклонён. После дополнения поля выполнены три проверки. Правило
блокировки и границы доверия изложены в README. Для HIGH без исправлений
рекомендуется сверить доступность уязвимых функций в runtime и повторить
скан при обновлении базы. Находки UNKNOWN требуют отдельного разбора.
Перед первым выпуском проверить защиту main, доступ GITHUB_TOKEN к пакету,
план GitHub для attestations и допустимость публичного журнала Sigstore.
Не считать подпись подтверждённой до успешной проверки на GitHub.
