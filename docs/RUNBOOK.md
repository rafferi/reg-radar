# Инструкция по запуску «Регуляторного радара»

Документ описывает локальный запуск в чистом окружении Python 3.12 и контейнерный запуск через Docker Compose с сохранением базы данных, оригиналов публикаций и векторного индекса Chroma между перезапусками.

---

## 1. Подготовка переменных окружения

Скопируйте шаблон переменных окружения:

```bash
cp .env.example .env
```

На Windows (PowerShell):

```powershell
Copy-Item .env.example .env
```

Основные параметры `.env`:
- `DATABASE_URL` — строка подключения к БД (локально по умолчанию `sqlite:///data/local/reg_radar.db`, в Docker Compose автоматически используется PostgreSQL).
- `RADAR_DATA_DIR`, `RADAR_RAW_DIR`, `RADAR_LOCK_DIR` — локальные каталоги для индекса Chroma, оригиналов HTML/PDF и блокировок планировщика (исключены из Git).
- `PARSER_INTERVAL` — интервал обхода по умолчанию в секундах (минимум `60`, по умолчанию `3600`).
- `RADAR_TIMEZONE` — часовой пояс IANA (по умолчанию `Europe/Moscow`).
- `CBR_CA_BUNDLE` — путь к корневому сертификату Минцифры РФ, если на вашей машине HTTPS к `cbr.ru` требует отдельный CA.
- `GIGACHAT_CREDENTIALS` — ключ GigaChat (требуется только для живого AI-анализа, для тестов и сбора не обязателен).

---

## 2. Локальный запуск (Python 3.12)

### Установка зависимостей
```bash
python -m venv .venv
# Linux / macOS:
source .venv/bin/activate
# Windows (PowerShell):
.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

### Проверка тестов
```bash
python -m pytest tests/test_ingest.py tests/test_monitoring.py -v
```

### Ручной сбор публикаций (ЦБ РФ и pravo.gov.ru)
```bash
# Сбор последних публикаций Банка России + экспорт образцов для AI-анализа (PublicationInput)
python -m radar.ingest --source cbr --limit 5 --export-analysis-json data/local/cbr_samples.json

# Сбор последних публикаций с портала официального опубликования (pravo.gov.ru)
python -m radar.ingest --source pravo --limit 5

# Загрузка одной конкретной ссылки (повторный запуск не создаёт дубль)
python -m radar.ingest --source cbr --url https://www.cbr.ru/press/event/?id=33021
```

### Запуск общего API и Swagger
```bash
uvicorn radar.monitoring.app:app --host 0.0.0.0 --port 8000
```
- Документация Swagger: `http://localhost:8000/docs`
- Проверка доступности: `GET http://localhost:8000/health`
- Статусы источников: `GET http://localhost:8000/sources/status`
- Настройки сервиса: `GET / PATCH http://localhost:8000/settings`
- Уведомления: `GET http://localhost:8000/notifications`, `PATCH http://localhost:8000/notifications/{id}/read`

Общий API включает также публикации, версии регламентов, ручной сбор и отчёты. См. [PRODUCT_API.md](PRODUCT_API.md). Фоновый поток API анализирует документы из общей БД; для живого анализа нужен ключ GigaChat и активный регламент.

### Запуск фонового планировщика (APScheduler)
В отдельном терминале (работает автономно, даже при закрытом браузере):

```bash
# Однократный прогон активных источников:
python -m radar.scheduler --once --limit 5

# Постоянный фоновый режим с немедленным первым обходом:
python -m radar.scheduler --run-immediately
```

### Запуск фронтенда (React + Vite)
```bash
cd frontend
npm ci
npm run dev
```

---

## 3. Запуск через Docker Compose (PostgreSQL + API + Scheduler + Frontend)

```bash
docker compose up --build -d
```

Сервисы после запуска:
- Фронтенд: `http://localhost:5173`
- API + Swagger: `http://localhost:8000/docs`
- Планировщик (`scheduler`): работает в отдельном контейнере и регулярно запускает обход активных источников.

### Сохранение данных между перезапусками
В `docker-compose.yml` используются два именованных тома:
- `postgres_data` → `/var/lib/postgresql/data` (публикации, редакции, журнал запусков, настройки, уведомления, результаты анализа и задания сбора).
- `radar_data` → `/app/data/local` (оригиналы HTML/PDF, индекс Chroma и кэш ONNX-модели).

Перезапуск без потери данных:
```bash
docker compose down
docker compose up -d
```

Остановка с полной очисткой томов (только для сброса тестового стенда):
```bash
docker compose down -v
```

## Полный обход источников и восстановление окна (Issues #3, #9)

Плановый и ручной сбор через API теперь не ограничивается первыми 10 документами. При первом обычном запуске окно начинается со вчерашнего дня по Москве. Его начало сохраняется отдельно для каждого источника в БД. После полного успешного обхода остаётся перекрытие в один день; при частичном сбое окно не сдвигается, сохранённые публикации не дублируются. Источник с ошибкой отмечается в журнале; другой продолжает работать.

Pravo использует параметры даты и метаданные официальной пагинации, проверяет общее число документов, дубликаты, границы окна и изменившийся список. CBR следует явным ссылкам rel=next в пределах источника. Неизвестная HTML-разметка и неполная пагинация не считаются успешным обходом. Лимит `--limit N` — только для диагностического запуска, он не продвигает сохранённое окно. Без лимита: `python -m radar.scheduler --once`.

Автоматические проверки используют локальные HTTP-фикстуры и SQLite; реальный охват источников и недельная эксплуатация требуют отдельного наблюдения. CBR не гарантирует наличие всех исторических страниц: источник нужно сверять вручную с оригиналом. Сканированные и слишком большие PDF остаются на ручной проверке.
