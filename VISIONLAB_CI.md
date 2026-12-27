# VisionLab — регрессионные проверки и поставка

## Что запускается

[GitHub Actions](.github/workflows/visionlab.yml) содержит сценарий для push в `ai-lab/baseline`, pull request в эту ветку и ручного запуска. Он использует Ubuntu 24.04, разрешение на чтение содержимого репозитория и не требует секретов рабочего стенда. Лимит времени — 60 минут. При новом изменении в том же PR предыдущая проверка отменяется.

1. Проверка [конфигурации Compose](compose.visionlab.ci.yml) и трёх сценариев отказа конвейера. Установка тестовых инструментов из отдельного lock-файла.
2. Сборка приложения и тренера из проверяемого коммита с тегом SHA. Проверка аудита, очереди, обучения и комплектности веб-сборки. Сетевой запрос OSV выполняется отдельно по [методике этапа 7](VISIONLAB_CHECKS.md).
3. Тесты Django на SQLite в контейнере без сети. Автоматическое развёртывание временного проекта `visionlab-ci-…` на случайном порту 127.0.0.1. У проекта отдельные PostgreSQL, хранилище изображений и очередь.
4. Проверка готовности API и trainer. Тесты Django в тестовой БД PostgreSQL, проверка применённых миграций, заполнение пустой базы синтетическими проектами. Сценарий заполнения сверяет имя временного проекта и отказывается работать с непустой базой.
5. Перезапуск API и повторная проверка готовности. В редакции этапа 10 скрипт visionlab_openapi.py сверяет маршруты и методы с Django, а после заполнения базы проверяет выбранные ответы через Django Client и JSON Schema. Вход под администратором, преподавателем и учеником в Chromium, Firefox и WebKit. Проверка доступности, геометрии и сохранения по [методике этапа 8](VISIONLAB_CHECKS.md). Пароль генерируется при запуске и передаётся только временным тестовым процессам.
6. В блоке finally Compose удаляет контейнеры, сеть и тома созданного проекта. При жёстком прерывании процесса проверьте остатки командой `docker compose ls -a`. Не используйте для очистки проекты ai-lab или visionlab-qa.

Ошибка сборки, теста, старта сервисов, проверки готовности или браузерного сценария завершает задание с ошибкой. Неудачный прогон не допускается к выдаче архива. Проверка миграций в этом сценарии не заменяет проверку обновления старой базы из резервной копии.

## Запуск в PowerShell

Нужны Docker Compose v2 с Linux-контейнерами, Python 3.11+, Node.js и npm. Запустите из корня проекта. Сборку для поставки выполняйте из чистой копии конкретного коммита.

```powershell
$sha = git rev-parse HEAD
$env:CI_APP_IMAGE = "visionlab/app:$sha"
$env:CI_TRAINER_IMAGE = "visionlab/trainer:$sha"
$env:NODE_PATH = "$PWD/scripts/ci/node_modules"
npm ci --prefix scripts/ci --ignore-scripts --no-audit --no-fund
if ($LASTEXITCODE) { throw 'npm ci' }
node scripts/ci/node_modules/playwright-core/cli.js install chromium firefox webkit
if ($LASTEXITCODE) { throw 'Playwright' }
docker build --build-arg "COMMIT_SHA=$sha" -t $env:CI_APP_IMAGE .
if ($LASTEXITCODE) { throw 'app' }
docker build -t $env:CI_TRAINER_IMAGE label_studio/visionlab
if ($LASTEXITCODE) { throw 'trainer' }
py -B scripts/test_visionlab_ci.py
if ($LASTEXITCODE) { throw 'pipeline tests' }
py -B scripts/visionlab_ci.py
if ($LASTEXITCODE) { throw 'regression' }
```

При повторной проверке готовых образов укажите их локальные теги в CI_APP_IMAGE и CI_TRAINER_IMAGE и пропустите обе сборки. Скрипт сам выбирает порт временного стенда. Никаких учётных записей в основном приложении создавать не требуется.

## Поставка

Обычные push и PR не загружают образы в GitHub. Для ручного запуска [GitHub требует присутствия workflow в основной ветке](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow). На момент настройки основная ветка форка — develop. Проверьте, что GitHub Actions разрешены для форка. Изменять настройки основной ветки и включать другие унаследованные процессы для локальной проверки не требуется.

После разрешения [вопросов распространения](VISIONLAB_DEPENDENCIES.md) можно выбрать ветку `ai-lab/baseline` и включить параметр `deliver` при ручном запуске. Только после успешной регрессии GitHub Actions прикрепит к запуску архив образов app и trainer, файл REVISION и SHA256SUMS сроком на один день. Учитывайте видимость артефактов в публичном форке. Пароли, база данных и пользовательские тома в пакет не включаются. Для запуска также потребуются образ PostgreSQL и соответствующая версия файлов Compose из репозитория.

После скачивания распакуйте пакет и проверьте `sha256sum -c SHA256SUMS` в Linux. Сверьте REVISION с ожидаемым SHA проверенного запуска. Затем выполните `docker image load -i visionlab.tar`. Для проверки установите CI_APP_IMAGE и CI_TRAINER_IMAGE на теги из архива и запустите регрессию. Рабочий стенд этим сценарием не изменяется. Перед отдельным обновлением рабочего стенда дождитесь завершения заданий и [создайте резервную копию](VISIONLAB_RECOVERY.md).
