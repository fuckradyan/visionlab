# Зависимости VisionLab на 23 декабря 2026 года

[Реестр](licenses/visionlab-components.json) содержит 146 записей приложения, 13 тренера и 1640 веб-сборки Linux, включая инструменты разработки. Для Python использован scripts/visionlab_inventory.py в каждом контейнере, для Bun — web/visionlab-inventory.mjs после установки по зафиксированному bun.lock. Проверка требований Python не выявила конфликтов.

В [OSV](https://osv.dev/) через /v1/querybatch проверено 1797 пар имени и версии с учётом повторов в разных окружениях. Исключены label-studio и @humansignal/*. По каждому совпадению взят уровень database_specific.severity. После объединения по GHSA осталось 43 уведомления (0 Critical, 5 High, 34 Moderate, 4 Low). Совпадение версии требует проверки использования пакета в конкретной сборке. Системные пакеты ОС и содержимое итогового JS-бандла отдельно не анализировались.

## Приоритеты

1. Для domutils и parse5 проверить переход родительских библиотек на совместимые ветки с domutils 4.1.0 и parse5 8.1.1. Принудительная замена основных версий может нарушить разбор HTML.
2. Проверить обновление цепочки Cypress → extract-zip в тестовом окружении. Для установленной ветки при проверке не найдено исправление. До завершения проверки использовать только доверенные архивы.
3. Следить за исправлением Pillow в обоих образах. При обновлении повторить проверку загрузки изображений и прогнозов по сохранённым моделям.

## Лицензии

В образ добавлен NOTICE. Для get-document 1.0.0 и react-konva-utils 0.2.0 требуется подтвердить условия конкретной поставки. Перед распространением проверить обязательства по pyuwsgi, psycopg, psycopg-binary и @humansignal/audio-file-decoder, комплект текстов лицензий и доступность исходников. Метаданные реестра сами по себе не подтверждают соблюдение всех условий.

## Совпадения по окружениям

| Окружение | Пакет | Версия | Уведомления OSV |
|---|---|---|---|
| app | pillow | 13.0.0 | [MODERATE GHSA-rr9w-vmjp-9cg9](https://osv.dev/vulnerability/GHSA-rr9w-vmjp-9cg9) |
| trainer | pillow | 13.0.0 | [MODERATE GHSA-rr9w-vmjp-9cg9](https://osv.dev/vulnerability/GHSA-rr9w-vmjp-9cg9) |
| frontend | @hono/node-server | 1.19.14 | [MODERATE GHSA-frvp-7c67-39w9](https://osv.dev/vulnerability/GHSA-frvp-7c67-39w9), [MODERATE GHSA-jpvv-r467-5p4w](https://osv.dev/vulnerability/GHSA-jpvv-r467-5p4w), [MODERATE GHSA-rmxm-3fg6-px4f](https://osv.dev/vulnerability/GHSA-rmxm-3fg6-px4f) |
| frontend | @vitest/mocker | 3.2.4 | [MODERATE GHSA-82fw-gwwq-j7x9](https://osv.dev/vulnerability/GHSA-82fw-gwwq-j7x9), [MODERATE GHSA-qxg6-89mg-rqv8](https://osv.dev/vulnerability/GHSA-qxg6-89mg-rqv8) |
| frontend | domutils | 2.8.0 | [HIGH GHSA-42h4-gpjh-8xhf](https://osv.dev/vulnerability/GHSA-42h4-gpjh-8xhf), [MODERATE GHSA-5pwf-qwq7-cwxj](https://osv.dev/vulnerability/GHSA-5pwf-qwq7-cwxj), [HIGH GHSA-67qx-9g9r-35qr](https://osv.dev/vulnerability/GHSA-67qx-9g9r-35qr), [MODERATE GHSA-f3vc-4w2g-4762](https://osv.dev/vulnerability/GHSA-f3vc-4w2g-4762), [MODERATE GHSA-pvqx-4ghw-x6gp](https://osv.dev/vulnerability/GHSA-pvqx-4ghw-x6gp) |
| frontend | domutils | 3.2.2 | [HIGH GHSA-42h4-gpjh-8xhf](https://osv.dev/vulnerability/GHSA-42h4-gpjh-8xhf), [MODERATE GHSA-5pwf-qwq7-cwxj](https://osv.dev/vulnerability/GHSA-5pwf-qwq7-cwxj), [HIGH GHSA-67qx-9g9r-35qr](https://osv.dev/vulnerability/GHSA-67qx-9g9r-35qr), [MODERATE GHSA-f3vc-4w2g-4762](https://osv.dev/vulnerability/GHSA-f3vc-4w2g-4762), [MODERATE GHSA-pvqx-4ghw-x6gp](https://osv.dev/vulnerability/GHSA-pvqx-4ghw-x6gp), [MODERATE GHSA-qx47-vpjg-465w](https://osv.dev/vulnerability/GHSA-qx47-vpjg-465w) |
| frontend | esbuild | 0.27.4 | [LOW GHSA-g7r4-m6w7-qqqr](https://osv.dev/vulnerability/GHSA-g7r4-m6w7-qqqr) |
| frontend | extract-zip | 2.0.1 | [HIGH GHSA-7pqw-9j4j-h8q3](https://osv.dev/vulnerability/GHSA-7pqw-9j4j-h8q3), [HIGH GHSA-jmr9-qjv8-65gv](https://osv.dev/vulnerability/GHSA-jmr9-qjv8-65gv) |
| frontend | fast-uri | 3.1.7 | [LOW GHSA-333x-w4r6-6crp](https://osv.dev/vulnerability/GHSA-333x-w4r6-6crp), [MODERATE GHSA-hrr3-gc8f-f4qj](https://osv.dev/vulnerability/GHSA-hrr3-gc8f-f4qj), [MODERATE GHSA-w74x-v6f9-j3xg](https://osv.dev/vulnerability/GHSA-w74x-v6f9-j3xg), [MODERATE GHSA-wjr9-j795-jxcr](https://osv.dev/vulnerability/GHSA-wjr9-j795-jxcr), [LOW GHSA-xhq7-xmqj-769h](https://osv.dev/vulnerability/GHSA-xhq7-xmqj-769h) |
| frontend | glob | 10.5.0 | [MODERATE GHSA-3g3m-2fjr-6pw4](https://osv.dev/vulnerability/GHSA-3g3m-2fjr-6pw4) |
| frontend | glob | 11.1.0 | [MODERATE GHSA-3g3m-2fjr-6pw4](https://osv.dev/vulnerability/GHSA-3g3m-2fjr-6pw4) |
| frontend | glob | 13.0.6 | [MODERATE GHSA-3g3m-2fjr-6pw4](https://osv.dev/vulnerability/GHSA-3g3m-2fjr-6pw4), [MODERATE GHSA-qxr8-q827-836c](https://osv.dev/vulnerability/GHSA-qxr8-q827-836c) |
| frontend | lodash | 4.18.0 | [MODERATE GHSA-f23m-r3pf-42rh](https://osv.dev/vulnerability/GHSA-f23m-r3pf-42rh) |
| frontend | minimatch | 10.2.4 | [MODERATE GHSA-c859-jr93-m5j4](https://osv.dev/vulnerability/GHSA-c859-jr93-m5j4), [MODERATE GHSA-g3hv-75wg-m249](https://osv.dev/vulnerability/GHSA-g3hv-75wg-m249) |
| frontend | minimatch | 9.0.9 | [MODERATE GHSA-c859-jr93-m5j4](https://osv.dev/vulnerability/GHSA-c859-jr93-m5j4), [MODERATE GHSA-g3hv-75wg-m249](https://osv.dev/vulnerability/GHSA-g3hv-75wg-m249) |
| frontend | moment | 2.29.4 | [MODERATE GHSA-4p3w-j4w9-5jqw](https://osv.dev/vulnerability/GHSA-4p3w-j4w9-5jqw) |
| frontend | parse5 | 7.3.0 | [HIGH GHSA-wp8c-jm64-5g84](https://osv.dev/vulnerability/GHSA-wp8c-jm64-5g84) |
| frontend | postcss-selector-parser | 6.1.2 | [MODERATE GHSA-67xj-gfww-g738](https://osv.dev/vulnerability/GHSA-67xj-gfww-g738), [MODERATE GHSA-rj75-hqrm-r3gf](https://osv.dev/vulnerability/GHSA-rj75-hqrm-r3gf), [LOW GHSA-w9m9-85wc-3x92](https://osv.dev/vulnerability/GHSA-w9m9-85wc-3x92) |
| frontend | postcss-selector-parser | 7.1.1 | [MODERATE GHSA-67xj-gfww-g738](https://osv.dev/vulnerability/GHSA-67xj-gfww-g738), [MODERATE GHSA-rj75-hqrm-r3gf](https://osv.dev/vulnerability/GHSA-rj75-hqrm-r3gf), [LOW GHSA-w9m9-85wc-3x92](https://osv.dev/vulnerability/GHSA-w9m9-85wc-3x92) |
| frontend | postcss-selector-parser | 7.1.6 | [MODERATE GHSA-67xj-gfww-g738](https://osv.dev/vulnerability/GHSA-67xj-gfww-g738) |
| frontend | qs | 6.15.0 | [MODERATE GHSA-4mjr-xmp4-gh2g](https://osv.dev/vulnerability/GHSA-4mjr-xmp4-gh2g), [MODERATE GHSA-6pq8-jhm2-2vcw](https://osv.dev/vulnerability/GHSA-6pq8-jhm2-2vcw), [MODERATE GHSA-q8mj-m7cp-5q26](https://osv.dev/vulnerability/GHSA-q8mj-m7cp-5q26), [MODERATE GHSA-x5fp-wj9c-mxmx](https://osv.dev/vulnerability/GHSA-x5fp-wj9c-mxmx) |
| frontend | sanitize-html | 2.17.2 | [MODERATE GHSA-8g6g-w2rq-xcmc](https://osv.dev/vulnerability/GHSA-8g6g-w2rq-xcmc), [MODERATE GHSA-9mrh-v2v3-xpfm](https://osv.dev/vulnerability/GHSA-9mrh-v2v3-xpfm), [MODERATE GHSA-cv27-6wvh-8x7j](https://osv.dev/vulnerability/GHSA-cv27-6wvh-8x7j), [MODERATE GHSA-g8qq-57p8-ggw5](https://osv.dev/vulnerability/GHSA-g8qq-57p8-ggw5), [MODERATE GHSA-jxwj-j7wr-gfrw](https://osv.dev/vulnerability/GHSA-jxwj-j7wr-gfrw), [MODERATE GHSA-vccv-cmxp-4j9h](https://osv.dev/vulnerability/GHSA-vccv-cmxp-4j9h), [MODERATE GHSA-x3q4-9hxx-gx8m](https://osv.dev/vulnerability/GHSA-x3q4-9hxx-gx8m) |
| frontend | terser | 5.46.1 | [MODERATE GHSA-6jpm-p5cq-9q44](https://osv.dev/vulnerability/GHSA-6jpm-p5cq-9q44) |
| frontend | uuid | 8.3.2 | [MODERATE GHSA-w5hq-g745-h8pq](https://osv.dev/vulnerability/GHSA-w5hq-g745-h8pq) |
