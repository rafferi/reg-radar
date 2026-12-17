# Устройство радара

## Состояние dev на коммите 8b5e288 и изменения этой ветки

```mermaid
flowchart LR
    CB[Банк России] --> C[Адаптер и парсер]
    C --> DB[(SQL и файлы)]
    MD[Markdown] --> R[RegulationStore]
    R --> V[(Chroma)]
    I[PublicationInput и CompanyProfile] --> A[AnalysisService]
    A --> G[GigaChat]
    A --> R
    A --> O[AnalysisResult]
    M[Учебные данные] --> F[React]
    F --> S[Markdown-сводка]
```

Сбор запускается из CLI. Граф анализа принимает подготовленный вход. Связь SQL → анализ → HTTP → React ещё предстоит реализовать. Ветка demo/predefense использует сохранённый сценарий. [Контракт интеграции](../api/README.md) вынесен на ревью.

## Целевая схема

```mermaid
flowchart TD
    Timer[Планировщик] --> Runner[Общий запуск]
    Site[React] --> API[FastAPI]
    API --> Runner
    Runner --> Collect[Сбор и извлечение]
    Collect --> Store[(Редакции)]
    Store --> AI[Анализ с профилем]
    AI --> Results[(Результаты и события)]
    Results --> API
```

Ручная и плановая проверки вызывают один процесс. Планировщик запускается отдельно в одном экземпляре. При тайм-ауте повторяем анализ сохранённой редакции. Отсутствие новых документов и сбой источника отображаем раздельно.

## Хранение

```mermaid
erDiagram
    publications ||--o{ publication_revisions : contains
    publications {
        int id PK
        string source
        string external_id
        string canonical_url
    }
    publication_revisions {
        int id PK
        int publication_id FK
        int revision
        string content_hash
        string original_path
    }
    ingest_attempts {
        int id PK
        string source
        string canonical_url
        string error_message
        datetime attempted_at
    }
```

Диаграмма показывает часть полей SQLAlchemy. Ошибки обхода сохраняются отдельно, даже если публикацию создать не удалось. Оригиналы хранятся на диске. Регламенты используют реестр версий и индекс Chroma. Для сохранения результатов планируется связать редакцию, версию регламента, профиль, модель и версию промпта. При смене любого из них требуется отдельный результат.

## Анализ

```mermaid
flowchart TD
    T{Текст читается?} -->|Нет| Review[Ручная проверка]
    T -->|Да| Class[GigaChat оценивает применимость]
    Class -->|Уверенно вне темы| Skip[Пропустить]
    Class -->|Нужен поиск| Search[Поиск пунктов по смыслу]
    Search --> Map[GigaChat предлагает связь и действие]
    Map --> Check{Пункт и обе цитаты подтверждены?}
    Check -->|Да| Save[Подтверждённые совпадения]
    Check -->|Нет оснований| Review
```

Локальная ONNX-модель кодирует запрос и пункты в векторы. Chroma возвращает кандидатов из зафиксированной версии. Валидатор проверяет номер и обе выдержки по сохранённым текстам. Подтверждение цитаты не гарантирует юридическую применимость. Ошибки вызова модели и поиска переводят обработку в failed. Для демо используйте только разрешённые данные.

## Запуск проверок

Из корня проекта в окружении Python 3.12 выполните следующие команды.

```sh
python -m pip install ".[dev]"
python -m pytest -q
python -m radar.ingest --help
cd frontend
npm ci
npm run lint
npm run build
```

Для реального сбора используйте python -m radar.ingest --limit 2 из корня. Настройки читаются из .env в текущем каталоге. Переменные процесса имеют приоритет над файлом. Секрет нужен для реального GigaChat. Параметры CORS_ORIGINS и PARSER_INTERVAL зарезервированы для будущих компонентов.

CLI настраивает журнал radar в stderr. Для записи в data/local/logs/radar.log задайте RADAR_LOG_FILE=true. Ротация по 2 МБ с тремя копиями. При запуске из другого процесса вызовите configure_logging(Settings()) один раз. Не журналируйте тела документов, ответы модели и секреты. Маскирование служит дополнительной защитой.

При развёртывании сохраняйте каталог данных между перезапусками. Для отдельного стенда проверьте повторный сбор, доступность старого пункта и совпадение сводки с карточкой по [учебным примерам](../../examples/README.md).
