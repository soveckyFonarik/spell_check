# Развёртывание archive-compare 0.1.0

Сервис сравнения эталонного архива DOCX с результатом прогона проверки правописания. Работает без БД,
авторизации и внешних сервисов. Все зависимости и код уже внутри Docker-образа.

## Состав пакета

| Файл | Назначение |
| --- | --- |
| `archive-compare-0.1.0.tar` | Docker-образ `archive-compare:0.1.0` |
| `docker-compose.archive-compare.yml` | готовый compose-файл |
| `archive-compare.env.example` | пример переменных окружения |
| `SHA256SUMS` | контрольные суммы файлов пакета |
| `README.md` | эта инструкция |

Образ: `linux/amd64`, пользователь `appuser` (non-root), встроенный `HEALTHCHECK`.

## Требования

- Docker (проверено на Docker 29; достаточно современного Docker с поддержкой `docker load`);
- Docker Compose v2 - только если запускаете через compose;
- порт 7048 на хосте (или другой, см. `ARCHIVE_COMPARE_PORT`);
- для ARM-хоста образ нужно пересобрать под `linux/arm64`: готовый tar собран под `amd64`.

## Быстрый запуск

```bash
# 1. Проверить целостность пакета
sha256sum -c SHA256SUMS

# 2. Загрузить образ
docker load -i archive-compare-0.1.0.tar

# 3. (необязательно) свои настройки
cp archive-compare.env.example .env

# 4. Запустить
docker compose -f docker-compose.archive-compare.yml up -d
```

Без compose:

```bash
docker run -d --name archive-compare --restart unless-stopped \
  -p 7048:7048 \
  archive-compare:0.1.0
```

Проверка:

```bash
curl http://127.0.0.1:7048/healthcheck   # {"status":"ok"}
```

Интерфейс: `http://<host>:7048`.

## Переменные окружения

Значения по умолчанию уже заданы в compose-файле и в образе.

| Переменная | По умолчанию | Назначение |
| --- | --- | --- |
| `ARCHIVE_COMPARE_HOST` | `0.0.0.0` в образе | адрес прослушивания |
| `ARCHIVE_COMPARE_PORT` | `7048` | порт |
| `ARCHIVE_COMPARE_MAX_UPLOAD_BYTES` | `524288000` (500 МБ) | максимальный размер одного zip |
| `ARCHIVE_COMPARE_MAX_FILES` | `20000` | максимум файлов в архиве |
| `ARCHIVE_COMPARE_MAX_TOTAL_BYTES` | `1073741824` (1 ГиБ) | максимум распакованного архива |
| `ARCHIVE_COMPARE_TTL_SECONDS` | `3600` | сколько хранить результат для скачивания Excel |
| `ARCHIVE_COMPARE_MAX_STORED` | `32` | максимум результатов в памяти |

Чтобы изменить порт, скопируйте `archive-compare.env.example` в `.env` рядом с compose-файлом и поправьте
`ARCHIVE_COMPARE_PORT` (порт публикуется и внутри контейнера, и на хосте).

## Эксплуатация

```bash
docker logs -f archive-compare
docker restart archive-compare
docker compose -f docker-compose.archive-compare.yml down
```

Обновление на новую версию: загрузите новый образ, поменяйте тег в `docker-compose.archive-compare.yml`,
выполните `docker compose ... up -d`. Откат - вернуть прежний тег и снова `up -d`.

## Ограничения

- Результаты сравнения хранятся в памяти процесса (TTL и лимит записей): не запускайте несколько реплик, если
  нужна ссылка на скачивание Excel; при перезапуске контейнера результаты теряются.
- Сравнение синхронное, одновременно выполняется не больше одного сравнения.
- Архивы могут содержать чувствительные документы: при публикации порта наружу предусмотрите сетевые ограничения
  или reverse proxy с авторизацией.
- Поддержки `artifacts.zip` с несколькими проходами (`pass_N/preds/...`) нет: подавайте zip с одним набором
  документов из `preds/`.