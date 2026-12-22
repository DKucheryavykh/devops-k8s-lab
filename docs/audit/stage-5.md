# Этап 5. CI/CD и GitOps

## Контрольная точка

Ветка feature/devops-lab-v2. Перед изменениями git diff и статус проверены,
29 файлов этапа 4. git diff --cached --check, компиляция Python, bash -n,
helm lint, helm template и docker compose config -q прошли.
Эвристический поиск типовых ключей, токенов и паролей без совпадений.
pytest отсутствует в системе, установка --no-index не нашла Flask.
Квота inotify 512, sudo -n потребовал пароль. Подробности и откат
в stage-4-final.md. Перезапуска не было.

## Аудит исходной реализации

Один job validate получал packages:write даже при валидации. Actions
ссылались на изменяемые теги. Проверялись синтаксис app.py, Compose,
Helm и Buildx. Публикация на main создавала latest и тег Git SHA.
Кэш gha уже был. Dockerfile закрепляет Python по digest, проверяет hashes
и pip check, запускает UID 10001. Тестовые зависимости отделены.
Chart рендерит восемь объектов, включая HTTPRoute. По умолчанию образ
локальный с pullPolicy Never. HPA управляет replicas. Установщик
мониторинга выполняет helm upgrade приложения. До передачи Argo CD
нужна блокировка этого пути и других команд управления релизом.

## Среда

В devops-lab-v2 три узла Kubernetes v1.37.0 Ready. CPU 179/104/85m,
RAM 1020/1279/803Mi. WSL 15 GiB, доступно 10 GiB, свободно 933 GiB
на диске. Действующие релизы devops-demo и monitoring, образ
devops-lab-v2-app:2.0.0-obs. По таблице совместимости
[Argo CD](https://argo-cd.readthedocs.io/en/stable/operator-manual/installation/)
для Kubernetes 1.37 подходит ветка Argo CD 3.6.

## Локальные испытания до получения доступа к зависимостям

| Проверка | Состояние | Доказательство |
|---|---|---|
| Docker build --network=none | FAIL | pip install --require-hashes завершился с кодом 1, нет автономного набора пакетов |
| Локальный образ 2.0.0-obs | PASS | cmp подтвердил совпадение app.py и gunicorn.conf.py. read-only, tmpfs, cap-drop ALL, no-new-privileges, случайный loopback-порт. /health, /ready, / и /metrics вернули 200. Контейнер остановлен |
| Обращение к локальному образу через CRI по digest | FAIL | На обоих worker ctr показывает sha256:d2fa3a0d4c89c79ef4dacd1a5e08849acd7eb6cd6535d39751fc1c849c86c10f. crictl inspecti по docker.io/library/devops-lab-v2-app@digest не вернул объект |
| pytest | NOT TESTED | Без pytest и пакетов в локальном кэше. Коммит этапа 4 отложен |
| Удалённый CI и публикация | NOT TESTED | Требуется отдельное разрешение |
| GitOps runtime | NOT TESTED | Управление остаётся у Helm |

## План передачи управления

1. Завершить установку зависимостей во временный venv, pytest и контроль индекса. Закоммитить только 29 файлов этапа 4.
2. Разделить проверку и публикацию. На PR разрешить только contents read. Публиковать после успешных проверок доверенных push с packages write. Проверить неизменяемость digest до продвижения.
3. Использовать GitOps Application с источником helm/devops-demo, отдельным values лаборатории и releaseName devops-demo. Ограничить AppProject точным репозиторием, devops-v2 и семью типами ресурсов из шаблона.
4. До миграции проверить доступность исходной и новой ревизии образа по digest на каждом worker. Сохранить приватную копию helm get values и манифеста вне Git. Заблокировать ручной upgrade из monitoring/scripts/install.sh и rollout из scripts/k8s/verify.py.
5. Проверить ручной diff Argo CD без prune, с прежними селекторами и Service. HPA сохраняет контроль replicas. Оставить историю Helm без helm uninstall. После проверки sync и health включить self-heal, требовать подтверждение удаления.
6. Проверить drift на безопасной метке, rolling update и возврат через Git revert, сверить targets, DNS, Gateway и HPA. Доставка изменений в отслеживаемую ветку требует отдельного разрешения.

Кластеры не менялись. Ни один удалённый workflow не запущен.
