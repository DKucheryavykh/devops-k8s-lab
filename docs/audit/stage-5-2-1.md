# Этап 5.2.1 — Remote CI Validation

**Готово к созданию Pull Request.** Проверен push в feature, отдельный запуск pull_request не проводился.

## Локальная проверка

Проверены feature/devops-lab-v2, 15 доступных коммитов до контрольной точки,
diff, новые файлы и .gitignore. Добавлены исключения для ключей, kubeconfig,
архивов и локальных отчётов. Gitleaks проверил историю и рабочее дерево.
Предыдущий отчёт stage-4-final фиксирует замену пароля Grafana, 401 на старый
пароль и отзыв сессии. Текущий Secret успешно прошёл авторизацию через
recover.py. Старый пароль не извлекался и повторно не использовался.

recover.py без одобрения CSR вернул PASS v2. DNS успешен на трёх узлах,
HPA 1% и три реплики, 29 targets UP, семь правил ok, alerts [], пять
дашбордов. Выполнено три GET. Workloads и PVC не менялись.

## Контроль публикации

Нет pull_request_target. Права по умолчанию пустые. validate получает
contents read. Только publish при push в main исходного репозитория
имеет запись packages, id-token и attestations. Release требует ручного
запуска на main, проверяет SemVer через переменную окружения и читает
attestations. На feature обе ветки публикации исключены условиями jobs.
В publish.sh добавлена проверка события push. Вход version передаётся
через env. Не обнаружена прямая подстановка пользовательских данных в run.

Первый выпуск мог упасть на tag ls при отсутствии пакета. Реальный
read-only HEAD несуществующего тега публичного тестового образа подтвердил
формат 404 regctl с завершающим двоеточием. Обработчик уточнён.
При совпадении SHA и digest повторная запись тега не нужна, при конфликте
публикация блокируется. Для повтора только publish берётся ID архива от
validate вместо имени с новым run_attempt. Если архив истёк, нужен полный
перезапуск. Другой digest при том же SHA блокирует автоматическую замену.

Локальные заглушки regctl и cosign без публикации подтвердили ожидаемые
результаты для 404, совпадения и конфликта, отказа 403, сбоя 500 и feature.
Заглушка Trivy проверила три отказа до сканирования — ошибка загрузки,
отсутствующая БД и метаданные старше 48 часов. Реальная загрузка и
сканирование проверены на этапе 5.2. Удалённые результаты учитываются отдельно.

## Контрольная точка и блокировка

Commit `75c2cef0e0e08efa9a2f87e03caf908653c07f3b`,
feat: implement secure container supply chain pipeline.
21 файл, +679 / −35. После коммита git status --porcelain был пуст.
Этот отчёт создан отдельно после коммита и оставлен вне индекса.
Origin fetch и push проверены, HTTPS github.com/DKucheryavykh/devops-k8s-lab.git.
Относительно локального origin/main исходящие коммиты 0ac3c4b, f394393,
7afe9e4, daed267, 3896a5b, 75c2cef. Перед push список сверен с удалёнными refs.

| Проверка | Итог |
|---|---|
| Gitleaks git --all HEAD, dir и staged | PASS |
| Скрипт validate.sh и отдельный Actionlint | PASS |
| Ruff, pytest и coverage | PASS, 16 файлов, 13 passed за 2,02 с, 92,42% |
| Compose, Helm, Kubeconform, Promtool | PASS, 47/47 объектов и 7 правил |
| Проверка приложения и мониторинга | PASS |
| GitHub CLI 2.108.0 | PASS после авторизации DKucheryavykh |
| Push | PASS, создана только feature/devops-lab-v2 |

## Удалённая проверка

При первом обращении CLI не был авторизован, push отложен.
После авторизации проверены права записи, адреса fetch/push и refs.
До push на origin была только main на 4393efa8f3647825b8a10f4afdff78ac97019d0f.
Переданы перечисленные выше шесть коммитов после dry-run,
без force и тегов. Для GitHub CLI использован SOCKS5 в окружении процесса.
[Первый запуск 50970905742](https://github.com/DKucheryavykh/devops-k8s-lab/actions/runs/50970905742)
получен по push и полному SHA 75c2cef0e0e08efa9a2f87e03caf908653c07f3b.

**SUCCESS**, попытка 1, 22 декабря 2026, 04:19:00–04:20:48 UTC, 108 с.
validate выполнялся 103 с. Удалённый HEAD совпал с локальным, main
остался на 4393efa. Пропуски подтверждены через API, а не только по условиям YAML.

| Job | ID | Итог |
|---|---|---|
| validate | [157355789708](https://github.com/DKucheryavykh/devops-k8s-lab/actions/runs/50970905742/job/157355789708) | success |
| release | [157355791847](https://github.com/DKucheryavykh/devops-k8s-lab/actions/runs/50970905742/job/157355791847) | skipped |
| publish | [157356661685](https://github.com/DKucheryavykh/devops-k8s-lab/actions/runs/50970905742/job/157356661685) | skipped |

### Все шаги validate

| № | Шаг | Итог |
|---|---|---|
| 1 | Set up job | success |
| 2 | Run actions/checkout | success |
| 3 | Install security tools | success |
| 4 | Run bash scripts/ci/secrets.sh | success |
| 5 | Run actions/setup-python | success |
| 6 | Install locked dependencies | success |
| 7 | Run bash scripts/ci/validate.sh | success |
| 8 | Audit every Python lock | success |
| 9 | Run docker/setup-docker-action | success |
| 10 | Run docker/setup-buildx-action | success |
| 11 | Build one OCI archive | success |
| 12 | Smoke, Trivy and CycloneDX | success |
| 13 | Загрузка security artifact | success |
| 14 | Передача OCI-архива для main | skipped |
| 24 | Post Build one OCI archive | success |
| 25 | Post Run docker/setup-buildx-action | success |
| 26 | Post Run docker/setup-docker-action | success |
| 27 | Post Run actions/setup-python | success |
| 28 | Post Run actions/checkout | success |
| 29 | Complete job | success |

### Сопоставление сред и результаты

- Локально Ubuntu в WSL2, venv CPython 3.12 и SOCKS5. В GitHub Actions
  ubuntu-24.04, Ubuntu 24.04.5 LTS, Python 3.12.16, отдельный Docker daemon.
- Удалённо прошли Gitleaks, pip check, Ruff lint/format, 13 pytest за
  2,61 с против 2,02 с локально. Покрытие в обеих средах 92,42% при пороге 90%.
- Compose, Helm lint/template, Kubeconform 47/47 без пропусков,
  Promtool 7 правил и unit-тесты, Actionlint прошли.
- В образе UID/GID 10001, корневая ФС read-only, capabilities сброшены,
  NoNewPrivs=1. /health, /ready, / и /metrics вернули 200.
- Runner предупредил об устаревшем Node.js 20 у docker/setup-docker-action.
  GitHub исполнил шаг на Node.js 24 успешно. Рекомендуется обновить закреплённый
  SHA после проверки версии с нативной поддержкой Node.js 24.

### Скачанные артефакты

Проверены размеры и контрольные суммы по данным GitHub. Второй файл
передан как gzip BuildKit, несмотря на суффикс API /zip. Распаковка успешна.

- [security-75c2cef0e0e08efa9a2f87e03caf908653c07f3b-1](https://github.com/DKucheryavykh/devops-k8s-lab/actions/runs/50970905742/artifacts/17510847112), 136713 байт, `sha256:f42041905be2bbe2dd36a8658cc00358086a1e4e08df02a26e37dfd1d7e1387b`.

- [DKucheryavykh~devops-k8s-lab~HY7D30.dockerbuild](https://github.com/DKucheryavykh/devops-k8s-lab/actions/runs/50970905742/artifacts/17510202684), 37511 байт, `sha256:a7a06ed80399be1878b01355128e9dc9182508c2cd9bbaacb4d75bc41643edce`.

В security ZIP девять читаемых JSON, проверена целостность архива.
Четыре отчёта pip-audit содержат 9 runtime, 5 test, 3 CI и 30 audit
зависимостей без известных уязвимостей. Trivy 0.77.0, база от
2026-12-22 01:12:17 UTC. В fs.json CVE не найдены. В config.json
3 LOW и 4 MEDIUM. В image.json 211 пар пакет/уязвимость без известного
исправления, включая 51 HIGH (15 разных CVE), 73 MEDIUM, 68 LOW,
19 UNKNOWN. CRITICAL нет. Порог не нарушен. Перед выпуском требуется
разбор HIGH и повторная проверка при обновлении базы.

CycloneDX 1.7 содержит 87 пакетов Debian и 9 Python-пакетов, имена и версии
Python сверены с app/requirements.txt. SHA-256 в metadata.component.hashes
и version соответствует строке exporting manifest в удалённом логе Buildx.

```text
sha256:04c62f1963947c4ef90d12a12d290697f8624d7f8a7bf9278c331e46181a2ca2
```

Это digest удалённой сборки, отличный от предыдущей локальной сборки этапа 5.2.
Образ не публиковался. Проверка подписи, provenance и первого выпуска GHCR
на feature не предусмотрена. Запуск прошёл с первой попытки. Дополнительных
коммитов и push не потребовалось. Pull Request, merge и теги не создавались.
Kubernetes и настройки репозитория в ходе удалённой проверки не менялись.
