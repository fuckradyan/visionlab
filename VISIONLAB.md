# VisionLab на двух компьютерах

Рабочая ветка — `ai-lab/baseline`. Исходный проект — [HumanSignal/label-studio](https://github.com/HumanSignal/label-studio), базовый коммит `53928fc07`. Лицензия и уведомления сохранены. Для продолжения работы в Codex открывайте корень клона с этим файлом.

[Автоматические проверки, временный стенд и поставка Docker-образов](VISIONLAB_CI.md)

[Комплект документации, руководства, OpenAPI и методика испытаний](docs/visionlab/README.md)

Для запуска готового проекта перейдите к разделу [Второй ПК](#второй-пк). Создание форка нужно только при публикации собственной копии.

## Первая публикация с исходного ПК

Создайте [свой форк](https://github.com/HumanSignal/label-studio/fork) с именем `visionlab`. Форк публичный. Перед отправкой проверьте автора и список файлов. Если в GitHub уже есть ваш форк, укажите его фактическое имя вместо `visionlab`. Команды выполняются в PowerShell из корня проекта.

```powershell
git status -sb
git log -1 --stat
$owner = "fuckradyan"
git remote add visionlab "https://github.com/$owner/visionlab.git"
git remote -v
```

Убедитесь, что адрес отправки `visionlab` ведёт к вашему форку. На исходном ПК `origin` указывает на HumanSignal. Если `visionlab` уже добавлен, пропустите добавление. Отправьте только рабочую ветку.

```powershell
git push -u visionlab ai-lab/baseline
git status -sb
```

Если Git запросит авторизацию, войдите через браузер. На сайте переключитесь на ветку `ai-lab/baseline`. Проверьте наличие этого файла. Открывать pull request в HumanSignal не требуется.

## Второй ПК

Установите Git for Windows и Docker Desktop с Linux-контейнерами. Запустите Docker Desktop. Понадобятся интернет для первой сборки, свободный порт 8080 и достаточно места для образов и зависимостей PyTorch. В PowerShell перейдите в каталог для проектов.

```powershell
$owner = "fuckradyan"
git clone -o visionlab --single-branch --branch ai-lab/baseline --depth 1 "https://github.com/$owner/visionlab.git" visionlab
Set-Location visionlab
git status -sb
.\scripts\visionlab.cmd
```

После сообщения `VisionLab ready` откройте [локальный стенд](http://localhost:8080/). На чистой базе скрипт создаёт четыре демоаккаунта и два проекта. Сохраните одноразовый вывод паролей в терминале. [Вход и отключение демо](README.md#первое-занятие). При запуске без демо владельцем организации становится первый зарегистрированный пользователь. См. [проверку кабинетов и обучения](VISIONLAB_CHECKS.md). Журнал сборки находится в `tmp\visionlab.log`.

Скрипт использует compose.visionlab.local.yml, а при наличии локального docker-compose.override.yml отдаёт ему приоритет. Запускайте стенд именно через скрипт. На одном компьютере клоны используют общий проект Compose `ai-lab`. Перед пересборкой дождитесь завершения активного обучения.

Git переносит код, миграции, тесты и документацию. Учётные записи, проекты, разметка, изображения и модели остаются в локальных томах Docker `ai-lab_lab-postgres`, `ai-lab_lab-data`, `ai-lab_experiments`. Если нужны существующие данные, сохраните исходный стенд для отдельного переноса. Не выполняйте `docker compose down -v` для этого стенда. Локальные черновики браузера сохраните через интерфейс до смены ПК.

## Каждая смена компьютера

Перед началом работы в чистой рабочей копии выполните `git pull --ff-only`. Если код изменился, повторите запуск скрипта. Если Git сообщает о расхождении истории, сохраните изменения и разберите конфликт без принудительной отправки.

Перед первым собственным коммитом на каждом ПК укажите локальное имя автора и адрес из [настроек GitHub](https://github.com/settings/emails). Для приватности можно взять адрес noreply.

```powershell
git config --local user.name (Read-Host "Git name")
git config --local user.email (Read-Host "Git email")
```

Перед уходом с ПК проверьте изменения. Выберите нужные правки через `git add -p`, новые файлы добавьте отдельно по имени. Проверьте, что в коммит не попали секреты или данные пользователей.

```powershell
git status -sb
git add -p
git diff --cached --stat
git commit -m "Update VisionLab"
git push visionlab ai-lab/baseline
git status -sb
```

## Контекст для продолжения

Реализованы кабинеты, импорт, разметка, эксперименты и контроль качества набора. Основной код находится в `label_studio/visionlab` и `web/apps/labelstudio/src/pages/Home`. См. [аудит](VISIONLAB_AUDIT.md) и [исходное обследование](AI_LAB_BASELINE.md). Реализованы [очередь и восстановление](VISIONLAB_QUEUE.md), мониторинг и проверка целостности весов новых моделей. Результаты перезапуска API, одновременных запросов и испытаний с 12 учениками приведены в аудите. См. [резервное копирование, миграции и восстановление](VISIONLAB_RECOVERY.md). История чата и исходное задание в Git не включены.
