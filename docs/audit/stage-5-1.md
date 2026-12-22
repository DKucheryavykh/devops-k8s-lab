# Этап 5.1 — Continuous Integration

## Входной контроль

Файл /etc/sysctl.d/99-devops-lab.conf найден, содержит fs.inotify.max_user_instances = 512.
В ядре 512. Перезапуск WSL не проводился. sudo не использовался.
Через существующий SOCKS5h PyPI и api.github.com ответили HTTP 200.
Создан отдельный venv вне рабочей копии.

Первый запуск pip остановился из-за отсутствия SOCKS. Через curl и JSON
PyPI выбран PySocks 1.7.1, проверен SHA-256. Wheel py27 отклонён, py3
установлен. pip установил requirements-dev.txt с проверкой хешей.
pip check PASS, pytest 13 passed in 1.49s, включая tests/test_recover.py.
Индекс 29 файлов (+3692 / −32), diff --cached --check PASS.
Gitleaks 8.30.1 git --staged --redact=100 проверил 148463 байта, no leaks found.
Первая попытка commit потребовала автора. Для одного вызова Git взяты
совпадающие реквизиты трёх предыдущих коммитов. Локальный daed267
«feat: implement observability and incident recovery». Настройки Git не менялись.

## Python, Helm и схемы

Ruff 0.17.8 закреплён. В явной конфигурации найдено 20 нарушений,
11 касались импортов. Исправлены замыкания в циклах, имена и явный strict
для zip. Форматирование охватывает 14 файлов. Ruff check PASS.
При пробном --source=app/app.py coverage не собрал данные. С --source=app
получено 92% по app/app.py (54 инструкции, 12 ветвей), pytest 13 passed.
Метрика относится к Flask. Gunicorn проверяется интеграционным тестом
в дочернем процессе. Порог 90% допускает небольшое изменение состава
ветвей и блокирует существенное снижение от текущих 92%.

Kubeconform 0.8.0 strict со схемами Kubernetes 1.37.0 и CRDs-catalog
по фиксированным ревизиям принял 43/43 объекта из 10 файлов, skipped 0.

## Правила

Promtool 3.17.0 проверил spec рабочего PrometheusRule, семь правил PASS.
Три группы тестов с фиксированными ожиданиями охватывают все семь firing,
переход ApplicationDown через 45 секунд и восстановление, подавление
HighErrorRate при малой выборке и ровно 5% ошибок.

## Workflow и инструменты

Валидация на pull_request в main, push в main и feature/devops-lab-v2.
Права по умолчанию пустые, validate получает contents read.
Publish требует успеха validate и push в main исходного репозитория.
Только он получает packages write и использует GITHUB_TOKEN для входа.
Checkout не сохраняет credentials. Все восемь uses закреплены полным SHA.
Лимиты 20 и 15 минут. В одной группе ref устаревшие запуски вне main
отменяются. У публикации отдельный scope кэша. Существующие теги latest
и SHA оставлены до 5.2. Dependabot еженедельно проверяет Actions, pip и Docker.

Helm 3.22.2, Kubeconform 0.8.0, Promtool 3.17.0 и Actionlint 1.7.12
скачаны через TLS. scripts/ci/tools.sh подтвердил SHA-256 всех четырёх архивов.
Для coverage 7.18.0, PyYAML 6.0.5 и Ruff 0.17.8 зафиксированы хеши wheels.
Локальная ОС Linux x86_64, Python 3.12. Файлы схем загружаются при проверке,
в случае их недоступности CI завершается ошибкой. Отсутствующие схемы не игнорируются.

## Итоговая матрица

| Сценарий | Результат | Наблюдение |
|---|---|---|
| Установка зависимостей и pip check | PASS | Конфликтов нет |
| Ruff check и format --check | PASS | 14 файлов |
| pytest с coverage | PASS | 13 passed in 1.98s, 92,42%, минимум 90% |
| Compose config --quiet | PASS | Код 0 |
| Helm lint --strict и template | PASS | 1 chart, 0 failed, рекомендация icon |
| Схемы | PASS | 43 valid, 0 invalid, 0 errors, 0 skipped |
| Promtool | PASS | 7 правил, 3 группы тестов |
| Actionlint | PASS | Код 0 |
| Локальный Buildx | PASS | --output=type=cacheonly, слой pip CACHED, новый COPY, без push |
| GitHub Actions, реальные права, concurrency, кэш gha | NOT TESTED | Удалённого запуска не было |
| Publish GHCR, автоматические PR Dependabot | NOT TESTED | Удалённых действий нет |

## Отрицательные проверки

Временная копия вне Git. PASS означает ожидаемый ненулевой код.
Первый тест с assert False остановил Ruff B011. Для изоляции проверки
pytest использовано assert 1 == 2. Полный validate.sh остановился
на pytest с 1 failed, 13 passed. Остальные проверки запускались по отдельности.

| Изменение | Проверка | Результат |
|---|---|---|
| Заведомо неверный assert | pytest | PASS, 1 |
| Неопределённое имя | Ruff F821 | PASS, 1 |
| Нарушенные пробелы | Ruff format | PASS, 1 |
| Несуществующий needs | Actionlint job-needs | PASS, 1 |
| Порог HighErrorRate 95% | Promtool test rules | PASS, 1 |
| Сломанная скобка | Promtool check rules | PASS, 1 |
| Список вместо строки image | Compose | PASS, 1 |
| fail в шаблоне | Helm template | PASS, 1 |
| Строка вместо sampleLimit | ServiceMonitor CRD | PASS, 1 |
| Строка вместо replicas | Deployment | PASS, 1 |

Для повторения положительной проверки см. README. Никаких команд изменения
workloads, установки Argo CD или push не выполнялось. Нет коммита 5.1.

## Контроль рабочего дерева

Git diff --check, проверка новых файлов через --no-index --check и bash -n
для scripts/ci прошли. Восемь ссылок uses сверены с полными SHA,
полученными через публичный GitHub API. Проверены структура Dependabot
и три экосистемы. Gitleaks dir проверил копию 27 изменённых и новых
файлов, включая промежуточный stage-5.md, без находок. Индекс пуст.
Предыдущий stage-5.md отражает состояние до устранения сетевой блокировки.
