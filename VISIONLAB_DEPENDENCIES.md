# Аудит 12.5 · 28 декабря 2026 года

Проверены установленные пакеты Python и замороженная установка Bun для Linux. В [реестре](licenses/visionlab-components.json) 146 пакетов приложения, 13 тренера и 1 616 веб-сборки. В [OSV](licenses/visionlab-osv.json) отправлены имена и версии 1 773 публичных записей. Два локальных пакета label-studio и @visionlab/owner-document исключены. Повторы между окружениями сохраняются. Уведомления считаются однократно по ID. Проверка не охватывает системные пакеты ОС и внешние службы.

| Срез | Critical | High | Moderate | Low | Всего |
|---|---:|---:|---:|---:|---:|
| До обновления | 0 | 5 | 13 | 1 | 19 |
| После обновления | 0 | 0 | 9 | 1 | 10 |

- Обновлены html-react-parser, типы sanitize-html и jsdom. В реестре остались domutils 4.1.2 и parse5 8.1.1. После обновления Cypress до 16.7.0 отсутствует extract-zip. Это обновление инструмента разработки. Основной сценарий VisionLab использует Playwright.
- Заменены react-konva-utils 0.2.0 на 1.1.3 с MIT и файлом LICENSE и get-document 1.0.0 на собственный адаптер DOM под лицензией проекта. Старое имя в resolutions обозначает интерфейс потребителей XPath. При сборке Node 24 проверяет фактическое разрешение обоих импортов, iframe и обратное преобразование выделения.
- В метаданных нет UNKNOWN. Сборка собрала 1 558 файлов уведомлений для 1 548 пар имя/версия. Для остальных 68 пар отдельно проверить комплектность перед распространением. Требуют внимания LGPL у audio-file-decoder, psycopg и psycopg-binary, а также GPL2 в метаданных pyuwsgi. Аудит метаданных не заменяет проверку условий поставки.
- Остаются уведомления для Pillow, @hono/node-server, @vitest/mocker, esbuild, glob, minimatch и uuid. Повторить оценку при следующем обновлении. Проверка в CI читает сохранённый отчёт, для актуализации выполнить scripts/visionlab_audit.py после сверки инвентаризации.
- Для локального учебного профиля ограничен CORS по умолчанию, включён X-Frame-Options, ответы API помечены private, no-store. Журнал доступа Nginx сохраняет путь без query и без Referer. Стенд рассчитан на loopback. Перед сетевой эксплуатацией нужны HTTPS, настройки HSTS, защищённые cookie и повторный check --deploy. Для внешнего встраивания и сторонних origin проверить совместимость отдельно.

## Исторический отчёт до 12.5

### Аудит VisionLab от 25 декабря 2026 года

В [реестре](licenses/visionlab-components.json) 146 пакетов API, 13 тренера и 1 648 веб-сборки Linux с инструментами разработки. В [отчёте OSV](licenses/visionlab-osv.json) проверено 1 806 записей, включая повторы между окружениями. Исключено локальное приложение label-studio. Для torch отброшена локальная метка +cpu. Уровни взяты из database_specific.severity, одна запись OSV учитывается один раз по ID. Проверка не охватывает пакеты базовых ОС и внешние службы.

| Срез | Critical | High | Moderate | Low | Всего |
|---|---:|---:|---:|---:|---:|
| 23 декабря | 0 | 5 | 34 | 4 | 43 |
| 25 декабря | 0 | 5 | 13 | 1 | 19 |

Изменены версии sanitize-html, lodash, moment, qs, fast-uri, terser, postcss-selector-parser, @hono/node-server и hast-util-raw. Для @hono/node-server 1.19.20 остаётся одно совпадение. Конфликтов обязательных зависимостей Python нет.

## Остаточные риски

- В картах JS для sanitize-html 2.19.0 найден путь через htmlparser2 12 и domutils 4.1.2. Для hast-util-raw 9.2.2 проверен вложенный parse5 8.1.1. Версии сопоставлены с web/bun.lock. Старые domutils 2.8.0 и 3.2.2 остаются в цепочках htmlparser2 7 и 10, parse5 7.3.0 — у jsdom 22. Их три High остаются в реестре до обновления родительских пакетов. Отсутствие пути в картах не доказывает отсутствие кода во всех поставках.
- Два High относятся к extract-zip 2.0.1 в Cypress. Не передавать сторонние архивы этому инструменту. Проверить новую версию Cypress с исправленной распаковкой перед обновлением CI.
- Для Pillow 13.0.0 в обоих образах остаётся уведомление об ImageMath. Прямых вызовов в модуле VisionLab не найдено. После исправления обновить оба образа и повторить тесты изображений и прогнозов.
- Проверить обновления Vitest, esbuild, glob, minimatch, uuid и серверного адаптера Hono вместе с вызывающими библиотеками. Повторить аудит перед выпуском.

## Лицензионный комплект

В /label-studio/licenses образа app есть реестр, отчёт OSV, frontend.json и frontend-notices.json. Последний содержит 1 586 файлов из 1 575 пар имени и версии. Для 73 пар не найден отдельный файл по используемой маске в корне пакета. В комплекте учтены инструменты сборки. Установленные Python-пакеты сохраняют собственные файлы в dist-info. Для google-crc32c и label-studio-sdk проверены заголовки Apache 2.0, для keymaster — MIT-LICENSE.

В повторной проверке метаданных npm, архивов и деревьев исходников [get-document 1.0.0](https://github.com/webmodules/get-document/tree/1ba68f43808a24a721307ce67f188c9eb38d1747) и [react-konva-utils 0.2.0](https://github.com/konvajs/react-konva-utils/tree/20496afd40b4cc0e9c1216cf8887e06c37caf4ec) по опубликованным gitHead не найдено явного указания лицензии.

**До распространения** подтвердить условия get-document 1.0.0 и react-konva-utils 0.2.0 либо заменить компоненты. Они есть в картах браузерного кода. Условия других версий на них не переносились. Проверить полноту текстов и соответствие исходников распространяемым файлам, включая вложенные библиотеки. Источники для сверки приведены ниже.

| Пакет | Метаданные | Источник |
|---|---|---|
| pyuwsgi 2.0.30.post1 | GPL2 | [Файлы PyPI](https://pypi.org/project/pyuwsgi/2.0.30.post1/#files) |
| psycopg и psycopg-binary 3.3.10 | LGPL-3.0-only | [Исходники psycopg](https://pypi.org/project/psycopg/3.3.10/#files), [колёса binary](https://pypi.org/project/psycopg-binary/3.3.10/#files) |
| @humansignal/audio-file-decoder 1.0.0-rc.4 | LGPL-2.1-or-later | [Репозиторий автора](https://github.com/humansignal/audio-file-decoder), текст LICENSE включён в frontend-notices.json |

## Совпадения по окружениям

| Окружение | Пакет | Версия | Уведомления OSV |
|---|---|---|---|
| app | pillow | 13.0.0 | [MODERATE GHSA-rr9w-vmjp-9cg9](https://osv.dev/vulnerability/GHSA-rr9w-vmjp-9cg9) |
| frontend | @hono/node-server | 1.19.20 | [MODERATE GHSA-rmxm-3fg6-px4f](https://osv.dev/vulnerability/GHSA-rmxm-3fg6-px4f) |
| frontend | @vitest/mocker | 3.2.4 | [MODERATE GHSA-82fw-gwwq-j7x9](https://osv.dev/vulnerability/GHSA-82fw-gwwq-j7x9), [MODERATE GHSA-qxg6-89mg-rqv8](https://osv.dev/vulnerability/GHSA-qxg6-89mg-rqv8) |
| frontend | domutils | 2.8.0 | [HIGH GHSA-42h4-gpjh-8xhf](https://osv.dev/vulnerability/GHSA-42h4-gpjh-8xhf), [MODERATE GHSA-5pwf-qwq7-cwxj](https://osv.dev/vulnerability/GHSA-5pwf-qwq7-cwxj), [HIGH GHSA-67qx-9g9r-35qr](https://osv.dev/vulnerability/GHSA-67qx-9g9r-35qr), [MODERATE GHSA-f3vc-4w2g-4762](https://osv.dev/vulnerability/GHSA-f3vc-4w2g-4762), [MODERATE GHSA-pvqx-4ghw-x6gp](https://osv.dev/vulnerability/GHSA-pvqx-4ghw-x6gp) |
| frontend | domutils | 3.2.2 | [HIGH GHSA-42h4-gpjh-8xhf](https://osv.dev/vulnerability/GHSA-42h4-gpjh-8xhf), [MODERATE GHSA-5pwf-qwq7-cwxj](https://osv.dev/vulnerability/GHSA-5pwf-qwq7-cwxj), [HIGH GHSA-67qx-9g9r-35qr](https://osv.dev/vulnerability/GHSA-67qx-9g9r-35qr), [MODERATE GHSA-f3vc-4w2g-4762](https://osv.dev/vulnerability/GHSA-f3vc-4w2g-4762), [MODERATE GHSA-pvqx-4ghw-x6gp](https://osv.dev/vulnerability/GHSA-pvqx-4ghw-x6gp), [MODERATE GHSA-qx47-vpjg-465w](https://osv.dev/vulnerability/GHSA-qx47-vpjg-465w) |
| frontend | esbuild | 0.27.4 | [LOW GHSA-g7r4-m6w7-qqqr](https://osv.dev/vulnerability/GHSA-g7r4-m6w7-qqqr) |
| frontend | extract-zip | 2.0.1 | [HIGH GHSA-7pqw-9j4j-h8q3](https://osv.dev/vulnerability/GHSA-7pqw-9j4j-h8q3), [HIGH GHSA-jmr9-qjv8-65gv](https://osv.dev/vulnerability/GHSA-jmr9-qjv8-65gv) |
| frontend | glob | 10.5.0 | [MODERATE GHSA-3g3m-2fjr-6pw4](https://osv.dev/vulnerability/GHSA-3g3m-2fjr-6pw4) |
| frontend | glob | 11.1.0 | [MODERATE GHSA-3g3m-2fjr-6pw4](https://osv.dev/vulnerability/GHSA-3g3m-2fjr-6pw4) |
| frontend | glob | 13.0.6 | [MODERATE GHSA-3g3m-2fjr-6pw4](https://osv.dev/vulnerability/GHSA-3g3m-2fjr-6pw4), [MODERATE GHSA-qxr8-q827-836c](https://osv.dev/vulnerability/GHSA-qxr8-q827-836c) |
| frontend | minimatch | 10.2.4 | [MODERATE GHSA-c859-jr93-m5j4](https://osv.dev/vulnerability/GHSA-c859-jr93-m5j4), [MODERATE GHSA-g3hv-75wg-m249](https://osv.dev/vulnerability/GHSA-g3hv-75wg-m249) |
| frontend | minimatch | 9.0.9 | [MODERATE GHSA-c859-jr93-m5j4](https://osv.dev/vulnerability/GHSA-c859-jr93-m5j4), [MODERATE GHSA-g3hv-75wg-m249](https://osv.dev/vulnerability/GHSA-g3hv-75wg-m249) |
| frontend | parse5 | 7.3.0 | [HIGH GHSA-wp8c-jm64-5g84](https://osv.dev/vulnerability/GHSA-wp8c-jm64-5g84) |
| frontend | uuid | 8.3.2 | [MODERATE GHSA-w5hq-g745-h8pq](https://osv.dev/vulnerability/GHSA-w5hq-g745-h8pq) |
| trainer | pillow | 13.0.0 | [MODERATE GHSA-rr9w-vmjp-9cg9](https://osv.dev/vulnerability/GHSA-rr9w-vmjp-9cg9) |
