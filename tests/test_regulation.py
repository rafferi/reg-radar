"""Автотесты модуля загрузки, версионирования и поиска регламента (Issue #2).

Все тексты регламентов в этом файле — учебные синтетические фикстуры,
построенные по примеру из `architecture.md` (не являются закрытыми документами).
Вызовы GigaChat в юнит-тестах замоканы и не расходуют квоту API.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from pydantic import ValidationError

from radar.regulation import (
    Clause,
    EmbeddingError,
    GigaChatEmbedder,
    LocalHashEmbedder,
    LocalOnnxEmbedder,
    RegulationIndexingError,
    RegulationParseError,
    RegulationStore,
    RegulationStoreError,
    compute_content_hash,
    extract_regulation_title,
    parse_regulation_markdown,
)

# Учебный синтетический регламент — редакция 1 (для автотестов Issue #2).
SYNTHETIC_REGULATION_V1 = """# Учебный регламент финансовой отчётности

## 4. Ежемесячная отчётность

### 4.1. Сбор первичных данных
Бухгалтер сверяет реестр кассовых операций до 10:00 рабочего дня.

### 4.2 Подготовка ежемесячного отчёта
Бухгалтер готовит выгрузку по утверждённому перечню полей.
"""

# Учебный синтетический регламент — редакция 2 (изменён п. 4.2 и добавлен п. 4.3).
SYNTHETIC_REGULATION_V2 = """# Учебный регламент финансовой отчётности

## 4. Ежемесячная отчётность

### 4.1. Сбор первичных данных
Бухгалтер сверяет реестр кассовых операций до 10:00 рабочего дня.

### 4.2 Подготовка ежемесячного отчёта
Бухгалтер готовит выгрузку по обновлённому перечню полей с учётом поля «Вид операции».

### 4.3 Контроль отправки отчёта в Банк России
Главный бухгалтер проверяет контрольные суммы и подтверждает отправку отчёта в Банк России.
"""


# ---------------------------------------------------------------------------
# 1. Pydantic-схемы (schemas.py)
# ---------------------------------------------------------------------------


def test_clause_strips_whitespace_and_is_immutable() -> None:
    clause = Clause(
        clause_id="  4.2 ",
        process="  Подготовка отчёта \n",
        text="\n  Точный текст пункта.  \n",
    )
    assert clause.clause_id == "4.2"
    assert clause.process == "Подготовка отчёта"
    assert clause.text == "Точный текст пункта."

    with pytest.raises(ValidationError):
        clause.text = "Попытка изменить текст"  # type: ignore[misc]


def test_clause_rejects_blank_fields() -> None:
    with pytest.raises(ValidationError):
        Clause(clause_id="   ", process="Процесс", text="Текст")

    with pytest.raises(ValidationError):
        Clause(clause_id="4.2", process="Процесс", text="   \n\t  ")


# ---------------------------------------------------------------------------
# 2. Парсер Markdown (parser.py)
# ---------------------------------------------------------------------------


def test_parser_handles_headings_lists_and_code_blocks() -> None:
    markdown = """# Учебный регламент

## 4. Ежемесячная отчётность

### 4.1. Сбор данных
Сверка реестра до 10:00.

### п. 4.2 — Подготовка ежемесячного отчёта
Бухгалтер выполняет шаги:
1. Проверяет перечень полей.
2. Формирует файл выгрузки.

```text
# Это комментарий внутри блока кода, а не заголовок
field = operation_type
```
"""
    assert extract_regulation_title(markdown) == "Учебный регламент"

    clauses = parse_regulation_markdown(markdown)
    assert [c.clause_id for c in clauses] == ["4.1", "4.2"]
    assert clauses[0].process == "Сбор данных"
    assert clauses[1].process == "Подготовка ежемесячного отчёта"
    assert "1. Проверяет перечень полей." in clauses[1].text
    assert "2. Формирует файл выгрузки." in clauses[1].text
    assert "# Это комментарий внутри блока кода" in clauses[1].text


def test_parser_handles_inline_numbered_clauses_and_section_inheritance() -> None:
    markdown = """# Учебный регламент

## Подготовка ежемесячного отчёта

4.1. Сбор первичных документов до 10:00.

**4.2.** Бухгалтер готовит выгрузку по утверждённому перечню полей.
При расхождениях уведомляет руководителя.

### 4.3
Проверка контрольных сумм перед отправкой.
"""
    clauses = parse_regulation_markdown(markdown)
    assert [c.clause_id for c in clauses] == ["4.1", "4.2", "4.3"]
    assert all(c.process == "Подготовка ежемесячного отчёта" for c in clauses)
    assert "При расхождениях уведомляет руководителя." in clauses[1].text
    assert clauses[2].text == "Проверка контрольных сумм перед отправкой."


def test_compute_content_hash_normalizes_line_endings() -> None:
    windows_text = "# Регламент\r\n## 1.1 Пункт\r\nТекст.\r\n"
    linux_text = "# Регламент\n## 1.1 Пункт\nТекст.\n"
    assert compute_content_hash(windows_text) == compute_content_hash(linux_text)


@pytest.mark.parametrize(
    ("bad_markdown", "expected_fragment"),
    [
        ("   \n\t ", "пуст"),
        ("# Заголовок\nОбычный текст без номеров пунктов.", "не найдено"),
        ("## 4.1 Первый\nТекст 1\n## 4.1 Второй\nТекст 2", "дубликат"),
        ("## 4.1 Пустой\n\n## 4.2 Непустой\nТекст", "не содержит текста"),
        ("## 4.1 Нормальный\nТекст\n## 4.2 Пустой в конце\n", "не содержит текста"),
    ],
    ids=["blank", "no_clauses", "duplicate_id", "empty_clause", "trailing_empty"],
)
def test_parser_raises_on_invalid_markdown(bad_markdown: str, expected_fragment: str) -> None:
    with pytest.raises(RegulationParseError, match=expected_fragment):
        parse_regulation_markdown(bad_markdown)


def test_parser_splits_inline_clause_after_heading_clause() -> None:
    """Регрессия P1 (parser.py:223): строка '4.2. ...' после '## 4.1 ...' — отдельный пункт."""
    markdown = """# Учебный регламент

## 4. Ежемесячная отчётность

### 4.1 Сбор первичных данных
Бухгалтер сверяет реестр операций до 10:00.

4.2. Бухгалтер готовит выгрузку по утверждённому перечню полей.
При изменении формы сверяет состав полей.
"""
    clauses = parse_regulation_markdown(markdown)
    assert [c.clause_id for c in clauses] == ["4.1", "4.2"]
    assert clauses[0].process == "Сбор первичных данных"
    assert clauses[0].text == "Бухгалтер сверяет реестр операций до 10:00."
    assert clauses[1].process == "Ежемесячная отчётность"
    assert clauses[1].text == (
        "Бухгалтер готовит выгрузку по утверждённому перечню полей.\n"
        "При изменении формы сверяет состав полей."
    )

    # Пустой заголовок "## 4.1 ..." перед соседним "4.2. ..." обязан падать с ошибкой.
    empty_before_sibling = """## 4.1 Пустой пункт

4.2. Текст второго пункта.
"""
    with pytest.raises(RegulationParseError, match="не содержит текста"):
        parse_regulation_markdown(empty_before_sibling)


def test_parser_handles_nested_fenced_code_blocks_by_char_and_length() -> None:
    """Регрессия P2 (parser.py:166): блок из 4 кавычек не закрывается строкой из 3 кавычек."""
    markdown = """````markdown
# Фейковый заголовок H1 внутри блока кода
```
# Ещё один фейковый заголовок
````

# Настоящий учебный регламент

## 4.1 Подготовка примера
Пример шаблона:

````markdown
```text
## 9.9 Фейковый пункт внутри примера
9.10. Ещё один фейковый пункт
```
~~~~
````

~~~~text
```
## 8.8 Фейковый пункт внутри блока из тильд
~~~~

## 4.2 Подготовка ежемесячного отчёта
Бухгалтер готовит выгрузку по утверждённому перечню полей.
"""
    assert extract_regulation_title(markdown) == "Настоящий учебный регламент"

    clauses = parse_regulation_markdown(markdown)
    assert [c.clause_id for c in clauses] == ["4.1", "4.2"]
    assert "## 9.9 Фейковый пункт внутри примера" in clauses[0].text
    assert "## 8.8 Фейковый пункт внутри блока из тильд" in clauses[0].text
    assert clauses[1].text == "Бухгалтер готовит выгрузку по утверждённому перечню полей."


def test_parser_preserves_unnumbered_subheading_and_text_inside_clause() -> None:
    """Регрессия P1 (parser.py:185): непронумерованный подзаголовок и текст под ним остаются в пункте."""
    markdown = """# Учебный регламент

## 4.1 Отчёт
### Срок
До пятницы
### Ответственный
Бухгалтер

## 4.2 Проверка
Сверка полей выгрузки.
"""
    clauses = parse_regulation_markdown(markdown)
    assert [c.clause_id for c in clauses] == ["4.1", "4.2"]
    assert clauses[0].process == "Отчёт"
    assert clauses[0].text == "### Срок\nДо пятницы\n### Ответственный\nБухгалтер"

    # Убеждаемся, что строка 'До пятницы' реально попадает в поиск по индексу.
    store = RegulationStore.in_memory(embedder=LocalHashEmbedder())
    store.upload_markdown(markdown, version="subhead-v1")
    hits = store.search("Срок сдачи отчёта до пятницы", top_k=1)
    assert hits[0].clause_id == "4.1"
    assert "До пятницы" in hits[0].text

    # Пустой пункт только с подзаголовком без текста перед следующим пунктом — всё ещё ошибка.
    empty_subhead = """## 4.1 Отчёт
### Срок

## 4.2 Проверка
Сверка полей.
"""
    with pytest.raises(RegulationParseError, match="не содержит текста"):
        parse_regulation_markdown(empty_subhead)


def test_parser_ignores_indented_headings_and_clauses() -> None:
    """Регрессия P1 (parser.py:177): отступ >= 4 пробелов или таб — блок кода, а не заголовок."""
    markdown = """    # Фейковый H1 в блоке с отступом

# Настоящий учебный регламент

## 4.1 Подготовка шаблона
Пример оформления заголовка:

    ## 4.2 Пример
\t## 4.2 Ещё пример
    4.2. И это тоже пример с отступом.

## 4.2 Настоящий пункт
Бухгалтер готовит выгрузку по утверждённому перечню полей.
"""
    assert extract_regulation_title(markdown) == "Настоящий учебный регламент"

    clauses = parse_regulation_markdown(markdown)
    assert [c.clause_id for c in clauses] == ["4.1", "4.2"]
    assert "    ## 4.2 Пример" in clauses[0].text
    assert "\t## 4.2 Ещё пример" in clauses[0].text
    assert "    4.2. И это тоже пример с отступом." in clauses[0].text
    assert clauses[1].process == "Настоящий пункт"


def test_parser_limits_process_inheritance_to_same_numbering_branch() -> None:
    """Регрессия P2 (parser.py:229): после 4.1.1 соседний 4.2 не берёт название из ветки 4.1."""
    markdown = """# Учебный регламент

## 4. Ежемесячная отчётность

### 4.1 Сбор первичных данных

4.1.1. Сверка реестра операций.

4.2. Бухгалтер готовит выгрузку по утверждённому перечню полей.
"""
    clauses = parse_regulation_markdown(markdown)
    assert [c.clause_id for c in clauses] == ["4.1.1", "4.2"]
    assert clauses[0].process == "Сбор первичных данных"
    assert clauses[1].process == "Ежемесячная отчётность"

    # Если родительского раздела '## 4.' нет, соседний 4.2 падает на заголовок документа, а не на 4.1.
    no_parent_section = """# Учебный регламент

## 4.1 Сбор первичных данных

4.1.1. Сверка реестра.

4.2. Выгрузка отчёта.
"""
    clauses2 = parse_regulation_markdown(no_parent_section)
    assert clauses2[0].process == "Сбор первичных данных"
    assert clauses2[1].process == "Учебный регламент"


def test_parser_preserves_nested_subheading_inside_inline_clause() -> None:
    """Регрессия P1 (parser.py:216): вложенный подзаголовок и текст сохраняются в inline-пункте."""
    markdown = """# Учебный регламент

## 4. Ежемесячная отчётность

4.2. Подготовить отчёт
### Срок
До пятницы

## 5. Контроль
5.1. Сверить подписи.
"""
    clauses = parse_regulation_markdown(markdown)
    assert [c.clause_id for c in clauses] == ["4.2", "5.1"]
    assert clauses[0].process == "Ежемесячная отчётность"
    assert clauses[0].text == "Подготовить отчёт\n### Срок\nДо пятницы"
    assert clauses[1].process == "Контроль"
    assert clauses[1].text == "Сверить подписи."

    # Проверяем, что 'До пятницы' реально попадает в поиск по индексу.
    store = RegulationStore.in_memory(embedder=LocalHashEmbedder())
    store.upload_markdown(markdown, version="inline-subhead-v1")
    hit = store.search("Срок подготовки отчёта до пятницы", top_k=1)[0]
    assert hit.clause_id == "4.2"
    assert "До пятницы" in hit.text

    # Также работает без внешнего заголовка раздела вообще.
    bare_inline = """4.2. Подготовить отчёт
### Срок
До пятницы
"""
    bare_clauses = parse_regulation_markdown(bare_inline)
    assert len(bare_clauses) == 1
    assert bare_clauses[0].clause_id == "4.2"
    assert bare_clauses[0].text == "Подготовить отчёт\n### Срок\nДо пятницы"


def test_parser_rejects_empty_heading_before_unrelated_deeper_branch() -> None:
    """Регрессия P1 (parser.py:225): пустой '## 4.1' перед '### 9.2' не пропускается молча."""
    unrelated_branch = """## 4.1 Отчёт

### 9.2 Совершенно другая ветка
Текст пункта 9.2.
"""
    with pytest.raises(RegulationParseError, match="4.1"):
        parse_regulation_markdown(unrelated_branch)

    # При этом пустой '## 4.1' перед своим дочерним '### 4.1.1' остаётся допустимым контейнером.
    valid_child_branch = """## 4.1 Отчёт

### 4.1.1 Подготовка выгрузки
Текст подпункта 4.1.1.
"""
    clauses = parse_regulation_markdown(valid_child_branch)
    assert [c.clause_id for c in clauses] == ["4.1.1"]
    assert clauses[0].process == "Подготовка выгрузки"


def test_parser_supports_top_level_single_number_clauses_distinct_from_nested_lists() -> None:
    """Регрессия P2 (parser.py:61): верхнеуровневые пункты '1.'/'2.' не путаются с вложенным списком."""
    top_level_doc = """# Учебный регламент

## Ежемесячная отчётность

1. Бухгалтер сверяет реестр кассовых операций до 10:00.

2. Бухгалтер готовит выгрузку по утверждённому перечню полей:
   1. Проверяет состав полей.
   2. Передаёт файл на подпись.
"""
    clauses = parse_regulation_markdown(top_level_doc)
    assert [c.clause_id for c in clauses] == ["1", "2"]
    assert clauses[0].process == "Ежемесячная отчётность"
    assert clauses[0].text == "Бухгалтер сверяет реестр кассовых операций до 10:00."
    assert clauses[1].process == "Ежемесячная отчётность"
    assert "   1. Проверяет состав полей." in clauses[1].text
    assert "   2. Передаёт файл на подпись." in clauses[1].text

    # Внутри составного пункта '4.2.' нумерованный список '1.' / '2.' остаётся частью пункта 4.2.
    compound_with_list = """## Ежемесячная отчётность

4.2. Бухгалтер выполняет шаги:
1. Проверяет состав полей.
2. Отправляет отчёт.
"""
    clauses2 = parse_regulation_markdown(compound_with_list)
    assert [c.clause_id for c in clauses2] == ["4.2"]
    assert "1. Проверяет состав полей." in clauses2[0].text
    assert "2. Отправляет отчёт." in clauses2[0].text


def test_parser_returns_to_top_level_numbering_after_subclause() -> None:
    """Регрессия P1 (parser.py:287): в цепочке '1.' -> '1.1.' -> '2.' сохраняются все 3 пункта."""
    markdown = """# Учебный регламент

## Ежемесячная отчётность

1. Проверить
1.1. Сверить поля
2. Отправить
"""
    clauses = parse_regulation_markdown(markdown)
    assert [c.clause_id for c in clauses] == ["1", "1.1", "2"]
    assert [c.text for c in clauses] == ["Проверить", "Сверить поля", "Отправить"]
    assert all(c.process == "Ежемесячная отчётность" for c in clauses)

    # Проверяем также более глубокую смешанную цепочку с вложенным списком внутри 1.1.
    deeper = """## Ежемесячная отчётность

1. Проверить
1.1. Сверить поля:
   1. Поле «Вид операции».
   2. Поле «Сумма».
1.2. Зафиксировать результат
2. Отправить
2.1. Подтвердить получение
3. Закрыть период
"""
    clauses2 = parse_regulation_markdown(deeper)
    assert [c.clause_id for c in clauses2] == ["1", "1.1", "1.2", "2", "2.1", "3"]
    assert "   1. Поле «Вид операции»." in clauses2[1].text
    assert clauses2[3].text == "Отправить"
    assert clauses2[5].text == "Закрыть период"


def test_parser_recognizes_standalone_empty_clause_line() -> None:
    """Регрессия P2 (parser.py:57): отдельная строка '4.3.' без текста — начало пункта, а не хвост 4.2."""
    trailing_empty = """## Ежемесячная отчётность

4.2. Подготовить отчёт.

4.3.
"""
    with pytest.raises(RegulationParseError, match="4.3"):
        parse_regulation_markdown(trailing_empty)

    middle_empty = """## Ежемесячная отчётность

4.2. Подготовить отчёт.

4.3.
4.4. Отправить отчёт.
"""
    with pytest.raises(RegulationParseError, match="4.3"):
        parse_regulation_markdown(middle_empty)

    # Если текст идёт со следующей строки после '4.3.', пункт 4.3 корректно собирается.
    next_line_body = """## Ежемесячная отчётность

4.2. Подготовить отчёт.

4.3.
Текст пункта 4.3 со следующей строки.
"""
    clauses = parse_regulation_markdown(next_line_body)
    assert [c.clause_id for c in clauses] == ["4.2", "4.3"]
    assert clauses[0].text == "Подготовить отчёт."
    assert clauses[1].text == "Текст пункта 4.3 со следующей строки."

    # Пустая верхнеуровневая строка '2.' без текста также отклоняется.
    empty_top_level = """## Раздел

1. Проверить.

2.
"""
    with pytest.raises(RegulationParseError, match="2"):
        parse_regulation_markdown(empty_top_level)


# ---------------------------------------------------------------------------
# 3. Адаптеры эмбеддингов (embeddings.py)
# ---------------------------------------------------------------------------


def test_local_hash_embedder_is_deterministic_and_normalizes_yo() -> None:
    embedder = LocalHashEmbedder(dimensions=128)
    v1, v2, v_punct = embedder.embed_texts(
        ["Ежемесячный отчёт", "ежемесячный отчет", "!!! ---"]
    )
    assert len(v1) == 128
    assert v1 == v2
    assert sum(x * x for x in v1) == pytest.approx(1.0, abs=1e-6)
    assert sum(x * x for x in v_punct) == pytest.approx(1.0, abs=1e-6)


def test_gigachat_embedder_batches_and_sorts_response_with_mock_client() -> None:
    calls: list[tuple[list[str], str]] = []

    class FakeGigaChatClient:
        def embeddings(self, texts: list[str], model: str) -> SimpleNamespace:
            calls.append((list(texts), model))
            # Возвращаем элементы в обратном порядке index, чтобы проверить сортировку.
            data = [
                SimpleNamespace(index=idx, embedding=[float(idx + 1), float(len(text))])
                for idx, text in reversed(list(enumerate(texts)))
            ]
            return SimpleNamespace(data=data)

    embedder = GigaChatEmbedder(
        client=FakeGigaChatClient(),
        model="Embeddings",
        batch_size=2,
    )
    vectors = embedder.embed_texts(["aa", "bbb", "cccc"])

    assert embedder.model_name == "Embeddings"
    assert len(calls) == 2
    assert calls[0] == (["aa", "bbb"], "Embeddings")
    assert calls[1] == (["cccc"], "Embeddings")
    assert vectors == [[1.0, 2.0], [2.0, 3.0], [1.0, 4.0]]


def test_gigachat_embedder_wraps_errors_and_requires_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GIGACHAT_CREDENTIALS", raising=False)
    with pytest.raises(EmbeddingError, match="GIGACHAT_CREDENTIALS"):
        GigaChatEmbedder()

    class BrokenClient:
        def embeddings(self, texts: list[str], model: str) -> SimpleNamespace:
            raise TimeoutError("Read timed out")

    embedder = GigaChatEmbedder(client=BrokenClient(), model="Embeddings")
    with pytest.raises(EmbeddingError, match="Read timed out"):
        embedder.embed_texts(["проверка"])

    class ShortResponseClient:
        def embeddings(self, texts: list[str], model: str) -> SimpleNamespace:
            return SimpleNamespace(data=[SimpleNamespace(index=0, embedding=[1.0, 0.0])])

    bad_count_embedder = GigaChatEmbedder(client=ShortResponseClient(), model="Embeddings")
    with pytest.raises(EmbeddingError, match="вместо ожидаемых 2"):
        bad_count_embedder.embed_texts(["раз", "два"])


def test_local_onnx_embedder_prefixes_masked_mean_pooling_and_l2_norm() -> None:
    seen_texts: list[list[str]] = []

    class FakeTokenizer:
        def encode_batch(self, texts: list[str]) -> list[SimpleNamespace]:
            seen_texts.append(list(texts))
            # Второй токен у первой строки — реальный, у второй — padding (mask=0).
            results = []
            for idx, _ in enumerate(texts):
                if idx % 2 == 0:
                    results.append(
                        SimpleNamespace(ids=[10, 20], attention_mask=[1, 1], type_ids=[0, 0])
                    )
                else:
                    results.append(
                        SimpleNamespace(ids=[10, 1], attention_mask=[1, 0], type_ids=[0, 0])
                    )
            return results

    class FakeOnnxSession:
        def get_inputs(self) -> list[SimpleNamespace]:
            return [
                SimpleNamespace(name="input_ids"),
                SimpleNamespace(name="attention_mask"),
                SimpleNamespace(name="token_type_ids"),
            ]

        def run(self, _output_names, feed: dict[str, np.ndarray]) -> list[np.ndarray]:
            batch_size = feed["input_ids"].shape[0]
            # Для каждого элемента: токен 0 = [3.0, 4.0], токен 1 = [999.0, -999.0] или [3.0, 4.0].
            out = np.zeros((batch_size, 2, 2), dtype=np.float32)
            for idx in range(batch_size):
                if feed["attention_mask"][idx, 1] == 0:
                    # Огромные значения в padding-позиции обязаны быть обнулены маской!
                    out[idx, 0] = [3.0, 4.0]
                    out[idx, 1] = [999.0, -999.0]
                else:
                    out[idx, 0] = [3.0, 0.0]
                    out[idx, 1] = [3.0, 8.0]  # среднее = [3.0, 4.0] -> L2 = [0.6, 0.8]
            return [out]

    embedder = LocalOnnxEmbedder(
        repo_id="Xenova/multilingual-e5-small",
        batch_size=2,
        session=FakeOnnxSession(),
        tokenizer=FakeTokenizer(),
    )

    doc_vecs = embedder.embed_documents(["пункт 1", "passage: пункт 2", "пункт 3"])
    query_vec = embedder.embed_query("изменение формы")

    assert embedder.model_name.startswith(
        f"Xenova/multilingual-e5-small@{embedder.revision}|file=onnx/model_quantized.onnx"
    )
    assert "|max_len=512|e5=1|pool=mean|norm=l2" in embedder.model_name
    # Проверили батчинг (2 + 1) и отсутствие двойного префикса 'passage: '
    assert seen_texts == [
        ["passage: пункт 1", "passage: пункт 2"],
        ["passage: пункт 3"],
        ["query: изменение формы"],
    ]
    # И для полного, и для padded-примера mean pooling + L2 дают [0.6, 0.8]
    for vec in [*doc_vecs, query_vec]:
        assert vec == pytest.approx([0.6, 0.8], abs=1e-6)


def test_store_uses_asymmetric_embed_documents_and_embed_query() -> None:
    calls: list[str] = []

    class TrackingEmbedder:
        model_name = "tracking-e5"

        def __init__(self) -> None:
            self._base = LocalHashEmbedder(model_name=self.model_name)

        def embed_texts(self, texts):
            calls.append("embed_texts")
            return self._base.embed_texts(texts)

        def embed_documents(self, texts):
            calls.append("embed_documents")
            return self._base.embed_texts(texts)

        def embed_query(self, query: str):
            calls.append("embed_query")
            return self._base.embed_texts([query])[0]

    store = RegulationStore.in_memory(embedder=TrackingEmbedder())
    store.upload_markdown(SYNTHETIC_REGULATION_V1, version="training-v1")
    store.search("ежемесячный отчёт", top_k=1)

    assert calls == ["embed_documents", "embed_query"]


def test_onnx_embedder_compatibility_key_includes_revision_and_vector_settings(
    tmp_path: Path,
) -> None:
    """Регрессия P2 (embeddings.py:89, 94): смена ревизии или настроек ловится, ветки вроде 'main' запрещены."""
    sha_a = "a" * 40
    sha_b = "b" * 40
    sha_c = "c" * 40

    # Для альтернативных ONNX-моделей требуется фиксированный 40-символьный commit SHA.
    with pytest.raises(ValueError, match="commit SHA"):
        LocalOnnxEmbedder(repo_id="Xenova/multilingual-e5-base")
    with pytest.raises(ValueError, match="commit SHA"):
        LocalOnnxEmbedder(repo_id="Xenova/multilingual-e5-base", revision="main")
    with pytest.raises(ValueError, match="commit SHA"):
        LocalOnnxEmbedder(repo_id="Xenova/multilingual-e5-small", revision="main")

    alt_pinned = LocalOnnxEmbedder(repo_id="Xenova/multilingual-e5-base", revision=sha_c.upper())
    assert alt_pinned.revision == sha_c
    assert f"Xenova/multilingual-e5-base@{sha_c}" in alt_pinned.model_name

    base = LocalOnnxEmbedder(
        repo_id="Xenova/multilingual-e5-small",
        revision=sha_a,
        model_filename="onnx/model_quantized.onnx",
        max_length=512,
        use_e5_prefixes=True,
    )
    diff_revision = LocalOnnxEmbedder(
        repo_id="Xenova/multilingual-e5-small",
        revision=sha_b,
        model_filename="onnx/model_quantized.onnx",
        max_length=512,
        use_e5_prefixes=True,
    )
    diff_file = LocalOnnxEmbedder(
        repo_id="Xenova/multilingual-e5-small",
        revision=sha_a,
        model_filename="onnx/model.onnx",
        max_length=512,
        use_e5_prefixes=True,
    )
    diff_max_len = LocalOnnxEmbedder(
        repo_id="Xenova/multilingual-e5-small",
        revision=sha_a,
        model_filename="onnx/model_quantized.onnx",
        max_length=256,
        use_e5_prefixes=True,
    )
    diff_prefix = LocalOnnxEmbedder(
        repo_id="Xenova/multilingual-e5-small",
        revision=sha_a,
        model_filename="onnx/model_quantized.onnx",
        max_length=512,
        use_e5_prefixes=False,
    )

    for variant in (diff_revision, diff_file, diff_max_len, diff_prefix):
        assert variant.model_name != base.model_name

    # Проверяем реальную защиту RegulationStore при изменении настроек модели эмбеддингов.
    data_dir = tmp_path / "compat_check_dir"
    store_256 = RegulationStore(embedder=LocalHashEmbedder(dimensions=256), persist_dir=data_dir)
    store_256.upload_markdown(SYNTHETIC_REGULATION_V1, version="training-v1")

    store_128 = RegulationStore(embedder=LocalHashEmbedder(dimensions=128), persist_dir=data_dir)
    with pytest.raises(RegulationStoreError, match="Несовпадение модели эмбеддингов"):
        store_128.search("ежемесячный отчёт")

    # И отдельно для LocalOnnxEmbedder с разными настройками на том же индексе:
    class StubOnnx(LocalOnnxEmbedder):
        def _encode_prepared(self, texts: list[str]) -> list[list[float]]:
            return LocalHashEmbedder(dimensions=32).embed_texts(texts)

    onnx_dir = tmp_path / "onnx_compat_dir"
    store_rev_a = RegulationStore(
        embedder=StubOnnx(revision=sha_a, max_length=512, use_e5_prefixes=True),
        persist_dir=onnx_dir,
    )
    store_rev_a.upload_markdown(SYNTHETIC_REGULATION_V1, version="training-v1")

    for incompatible in (
        StubOnnx(revision=sha_b, max_length=512, use_e5_prefixes=True),
        StubOnnx(revision=sha_a, max_length=256, use_e5_prefixes=True),
        StubOnnx(revision=sha_a, max_length=512, use_e5_prefixes=False),
        StubOnnx(revision=sha_a, model_filename="onnx/model.onnx"),
    ):
        other_store = RegulationStore(embedder=incompatible, persist_dir=onnx_dir)
        with pytest.raises(RegulationStoreError, match="Несовпадение модели эмбеддингов"):
            other_store.search("ежемесячный отчёт")

    # Регрессия P2 (embeddings.py:118): даже при одинаковом пользовательском model_name
    # разные SHA или настройки векторизации дают разные ключи совместимости.
    alias_dir = tmp_path / "onnx_alias_compat_dir"
    store_alias_a = RegulationStore(
        embedder=StubOnnx(model_name="shared-alias", revision=sha_a, max_length=512),
        persist_dir=alias_dir,
    )
    store_alias_a.upload_markdown(SYNTHETIC_REGULATION_V1, version="training-v1")

    for incompatible_alias in (
        StubOnnx(model_name="shared-alias", revision=sha_b, max_length=512),
        StubOnnx(model_name="shared-alias", revision=sha_a, max_length=256),
        StubOnnx(model_name="shared-alias", revision=sha_a, use_e5_prefixes=False),
        StubOnnx(model_name="shared-alias", revision=sha_a, model_filename="onnx/model.onnx"),
    ):
        assert incompatible_alias.model_name != store_alias_a._embedder.model_name
        store_alias_other = RegulationStore(embedder=incompatible_alias, persist_dir=alias_dir)
        with pytest.raises(RegulationStoreError, match="Несовпадение модели эмбеддингов"):
            store_alias_other.search("ежемесячный отчёт")

    # Для LocalHashEmbedder с одинаковым model_name, но разной размерностью ключ тоже различается.
    assert (
        LocalHashEmbedder(model_name="shared-hash", dimensions=256).model_name
        != LocalHashEmbedder(model_name="shared-hash", dimensions=128).model_name
    )


# ---------------------------------------------------------------------------
# 4. Версионированное хранилище Chroma (store.py) — критерий приёмки Issue #2
# ---------------------------------------------------------------------------


def test_two_versions_switch_active_while_preserving_old_version_references() -> None:
    """Критерий приёмки specs/02-regulation.md:
    загрузить две редакции -> новая доступна поиску, старая карточка ссылается на прежнюю.
    """
    store = RegulationStore.in_memory(embedder=LocalHashEmbedder())

    # Загрузка редакции 1
    v1 = store.upload_markdown(
        SYNTHETIC_REGULATION_V1,
        version="training-v1",
        source_filename="regulation_v1.md",
    )
    assert v1.status == "active"
    assert v1.is_active is True
    assert v1.embedding_model == "local-hash-v1|dim=256"
    assert store.get_active_version() is not None
    assert store.get_active_version().version == "training-v1"

    v1_hits = store.search(
        "В ежемесячный отчёт добавлено новое поле выгрузки",
        top_k=5,  # Специально больше числа пунктов (2), чтобы проверить безопасное ограничение.
    )
    assert len(v1_hits) == 2
    assert v1_hits[0].clause_id == "4.2"
    assert v1_hits[0].regulation_version == "training-v1"
    assert v1_hits[0].text == "Бухгалтер готовит выгрузку по утверждённому перечню полей."

    # Загрузка редакции 2
    v2 = store.upload_markdown(
        SYNTHETIC_REGULATION_V2,
        version="training-v2",
        source_filename="regulation_v2.md",
    )
    assert v2.status == "active"
    assert v2.is_active is True
    assert store.get_active_version().version == "training-v2"

    # Старая редакция стала inactive, но не пропала из реестра
    v1_after = store.get_version("training-v1")
    assert v1_after is not None
    assert v1_after.status == "inactive"
    assert v1_after.is_active is False

    # Поиск по умолчанию идёт уже по новой версии v2 и находит новый пункт 4.3
    v2_hits = store.search(
        "Главный бухгалтер подтверждает отправку отчёта в Банк России",
        top_k=2,
    )
    assert v2_hits[0].clause_id == "4.3"
    assert v2_hits[0].regulation_version == "training-v2"

    # Старая карточка, сохранённая с regulation_version='training-v1',
    # по-прежнему получает старую формулировку пункта 4.2 и не видит 4.3.
    old_42 = store.get_clause("training-v1", "4.2")
    new_42 = store.get_clause("training-v2", "4.2")
    assert old_42 is not None
    assert new_42 is not None
    assert old_42.text == "Бухгалтер готовит выгрузку по утверждённому перечню полей."
    assert "Вид операции" in new_42.text
    assert store.get_clause("training-v1", "4.3") is None

    # Явный поиск по исторической версии v1 тоже работает
    historical_hits = store.search("перечень полей выгрузки", top_k=1, version="training-v1")
    assert historical_hits[0].regulation_version == "training-v1"
    assert historical_hits[0].clause_id == "4.2"
    assert historical_hits[0].text == old_42.text


def test_failed_indexing_keeps_previous_active_version_and_allows_retry() -> None:
    class FlakyEmbedder:
        model_name = "local-hash-v1"

        def __init__(self) -> None:
            self._delegate = LocalHashEmbedder(model_name=self.model_name)
            self.should_fail = False

        def embed_texts(self, texts):
            if self.should_fail:
                raise EmbeddingError("GigaChat API timeout")
            return self._delegate.embed_texts(texts)

    embedder = FlakyEmbedder()
    store = RegulationStore.in_memory(embedder=embedder)

    store.upload_markdown(SYNTHETIC_REGULATION_V1, version="training-v1")
    embedder.should_fail = True

    with pytest.raises(RegulationIndexingError, match="GigaChat API timeout"):
        store.upload_markdown(SYNTHETIC_REGULATION_V2, version="training-v2")

    # API восстановился: проверяем, что прежняя версия v1 осталась активной и рабочей
    embedder.should_fail = False
    active = store.get_active_version()
    assert active is not None and active.version == "training-v1"
    assert store.search("ежемесячный отчёт", top_k=1)[0].regulation_version == "training-v1"

    # Провальная версия зафиксирована со статусом failed и причиной
    failed_v2 = store.get_version("training-v2")
    assert failed_v2 is not None
    assert failed_v2.status == "failed"
    assert failed_v2.is_active is False
    assert failed_v2.error_message is not None and "timeout" in failed_v2.error_message

    # Поиск по failed-версии запрещён
    with pytest.raises(RegulationStoreError, match="недоступна для поиска"):
        store.search("отчёт", version="training-v2")

    # После восстановления API ту же версию v2 можно успешно дозагрузить повторно
    retried_v2 = store.upload_markdown(SYNTHETIC_REGULATION_V2, version="training-v2")
    assert retried_v2.status == "active"
    assert store.get_active_version().version == "training-v2"


def test_duplicate_version_id_is_rejected() -> None:
    store = RegulationStore.in_memory(embedder=LocalHashEmbedder())
    store.upload_markdown(SYNTHETIC_REGULATION_V1, version="training-v1")

    with pytest.raises(RegulationStoreError, match="уже существует"):
        store.upload_markdown(SYNTHETIC_REGULATION_V2, version="training-v1")


def test_persistent_store_survives_restart_and_guards_embedding_model(tmp_path: Path) -> None:
    data_dir = tmp_path / "regulation_data"

    # Первый запуск: загружаем две версии на диск
    store_first = RegulationStore(embedder=LocalHashEmbedder(), persist_dir=data_dir)
    store_first.upload_markdown(SYNTHETIC_REGULATION_V1, version="редакция-1")
    store_first.upload_markdown(SYNTHETIC_REGULATION_V2, version="редакция-2")
    assert (data_dir / "versions.json").exists()

    # Имитация перезапуска приложения: создаём новый RegulationStore на той же папке
    store_restarted = RegulationStore(embedder=LocalHashEmbedder(), persist_dir=data_dir)
    assert [v.version for v in store_restarted.list_versions()] == ["редакция-1", "редакция-2"]
    assert store_restarted.get_active_version().version == "редакция-2"
    assert store_restarted.get_clause("редакция-1", "4.2") is not None

    hits = store_restarted.search("отправка отчёта в Банк России", top_k=1)
    assert hits[0].regulation_version == "редакция-2"
    assert hits[0].clause_id == "4.3"

    # Попытка искать другой моделью эмбеддингов должна быть явно остановлена
    wrong_model_store = RegulationStore(
        embedder=LocalHashEmbedder(model_name="other-embedding-model"),
        persist_dir=data_dir,
    )
    with pytest.raises(RegulationStoreError, match="Несовпадение модели эмбеддингов"):
        wrong_model_store.search("отчёт")


def test_search_validation_and_empty_store_errors() -> None:
    store = RegulationStore.in_memory(embedder=LocalHashEmbedder())

    with pytest.raises(RegulationStoreError, match="Нет активной версии"):
        store.search("отчёт")

    store.upload_markdown(SYNTHETIC_REGULATION_V1, version="training-v1")

    with pytest.raises(ValueError, match="не должен быть пустым"):
        store.search("   ")

    with pytest.raises(ValueError, match="положительным"):
        store.search("отчёт", top_k=0)

    with pytest.raises(RegulationStoreError, match="не найдена"):
        store.search("отчёт", version="missing-v99")


def test_two_store_instances_on_same_dir_preserve_history_and_survive_restart(
    tmp_path: Path,
) -> None:
    """Регрессия P1 (store.py:342): два экземпляра на одном каталоге не затирают историю."""
    data_dir = tmp_path / "shared_regulation_dir"

    # Оба экземпляра открываются до загрузок (как два воркера или API + планировщик).
    store_a = RegulationStore(embedder=LocalHashEmbedder(), persist_dir=data_dir)
    store_b = RegulationStore(embedder=LocalHashEmbedder(), persist_dir=data_dir)

    store_a.upload_markdown(SYNTHETIC_REGULATION_V1, version="training-v1")
    store_b.upload_markdown(SYNTHETIC_REGULATION_V2, version="training-v2")

    # Оба живых экземпляра видят обе редакции без потери v1.
    for live_store in (store_a, store_b):
        assert [v.version for v in live_store.list_versions()] == ["training-v1", "training-v2"]
        assert live_store.get_active_version() is not None
        assert live_store.get_active_version().version == "training-v2"
        assert live_store.get_version("training-v1").status == "inactive"
        assert live_store.get_clause("training-v1", "4.2").text == (
            "Бухгалтер готовит выгрузку по утверждённому перечню полей."
        )

    # После перезапуска с диска доступны обе редакции и поиск по обеим.
    store_restarted = RegulationStore(embedder=LocalHashEmbedder(), persist_dir=data_dir)
    assert [v.version for v in store_restarted.list_versions()] == ["training-v1", "training-v2"]
    assert store_restarted.get_active_version().version == "training-v2"
    assert store_restarted.search("отправка отчёта в Банк России", top_k=1)[0].regulation_version == (
        "training-v2"
    )
    v1_hit = store_restarted.search("перечень полей выгрузки", top_k=1, version="training-v1")[0]
    assert v1_hit.regulation_version == "training-v1"
    assert v1_hit.text == "Бухгалтер готовит выгрузку по утверждённому перечню полей."


def test_interrupted_indexing_status_can_be_retried_after_restart(tmp_path: Path) -> None:
    """Регрессия P2 (store.py:110): прерванная версия со статусом 'indexing' загружается повторно."""
    data_dir = tmp_path / "interrupted_dir"
    store = RegulationStore(embedder=LocalHashEmbedder(), persist_dir=data_dir)
    store.upload_markdown(SYNTHETIC_REGULATION_V1, version="training-v1")

    # Имитируем внезапное падение процесса на статусе 'indexing' для training-v2.
    registry_path = data_dir / "versions.json"
    raw = json.loads(registry_path.read_text(encoding="utf-8"))
    raw.append(
        {
            **raw[0],
            "version": "training-v2",
            "collection_name": "reg_training-v2_stale0000000",
            "status": "indexing",
            "is_active": False,
            "error_message": None,
        }
    )
    registry_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")

    restarted = RegulationStore(embedder=LocalHashEmbedder(), persist_dir=data_dir)
    assert restarted.get_active_version().version == "training-v1"
    assert restarted.get_version("training-v2").status == "indexing"

    # Повторная загрузка того же ID 'training-v2' должна успешно восстановиться.
    recovered = restarted.upload_markdown(SYNTHETIC_REGULATION_V2, version="training-v2")
    assert recovered.status == "active"
    assert recovered.is_active is True
    assert restarted.get_active_version().version == "training-v2"
    assert restarted.get_version("training-v1").status == "inactive"


def test_final_registry_write_failure_keeps_previous_active_version_in_search(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Регрессия P2 (store.py:210): при сбое финальной записи активной остаётся прежняя редакция."""
    data_dir = tmp_path / "final_write_fail_dir"
    store = RegulationStore(embedder=LocalHashEmbedder(), persist_dir=data_dir)
    store.upload_markdown(SYNTHETIC_REGULATION_V1, version="training-v1")

    real_write = store._write_registry_unlocked
    write_calls = {"count": 0}

    def fail_on_activation_write(versions) -> None:
        write_calls["count"] += 1
        # 1-я запись — статус 'indexing' (успешно), 2-я и далее — имитируем сбой диска.
        if write_calls["count"] >= 2:
            raise OSError("Simulated disk full during final commit")
        real_write(versions)

    monkeypatch.setattr(store, "_write_registry_unlocked", fail_on_activation_write)

    with pytest.raises(RegulationIndexingError, match="Simulated disk full"):
        store.upload_markdown(SYNTHETIC_REGULATION_V2, version="training-v2")

    # В поиске и в get_active_version обязана остаться прежняя редакция training-v1.
    assert store.get_active_version().version == "training-v1"
    hits = store.search("ежемесячный отчёт выгрузка", top_k=1)
    assert hits[0].regulation_version == "training-v1"
    assert hits[0].text == "Бухгалтер готовит выгрузку по утверждённому перечню полей."

    # После восстановления диска и перезапуска training-v2 можно успешно загрузить повторно.
    monkeypatch.setattr(store, "_write_registry_unlocked", real_write)
    restarted = RegulationStore(embedder=LocalHashEmbedder(), persist_dir=data_dir)
    assert restarted.get_active_version().version == "training-v1"
    retried = restarted.upload_markdown(SYNTHETIC_REGULATION_V2, version="training-v2")
    assert retried.status == "active"
    assert restarted.get_active_version().version == "training-v2"


def test_returned_regulation_version_is_immutable_snapshot() -> None:
    """Регрессия P2 (store.py:211): результат upload_markdown() нельзя мутировать."""
    store = RegulationStore.in_memory(embedder=LocalHashEmbedder())
    uploaded = store.upload_markdown(SYNTHETIC_REGULATION_V1, version="training-v1")

    assert isinstance(uploaded.clauses, tuple)
    with pytest.raises(ValidationError):
        uploaded.status = "failed"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        uploaded.clauses = ()  # type: ignore[misc]

    # Каждое чтение возвращает независимый снимок, а исходный пункт не повреждён.
    fetched = store.get_version("training-v1")
    assert fetched is not None
    assert fetched is not uploaded
    assert store.get_clause("training-v1", "4.2").text == (
        "Бухгалтер готовит выгрузку по утверждённому перечню полей."
    )


def test_demo_card_keeps_original_clause_text_after_uploading_new_edition(
    tmp_path: Path,
) -> None:
    """Приёмка ТЗ (architecture.md / specs/02-regulation.md):
    после загрузки новой редакции старая карточка (demo-01) открывает исходный текст п. 4.2.
    """
    data_dir = tmp_path / "acceptance_demo_dir"
    store = RegulationStore(embedder=LocalHashEmbedder(), persist_dir=data_dir)
    store.upload_markdown(SYNTHETIC_REGULATION_V1, version="training-v1")

    # Учебная карточка анализа по примеру GET /publications/demo-01 из architecture.md.
    saved_card = {
        "id": "demo-01",
        "regulation_version": "training-v1",
        "clause_id": "4.2",
        "clause_quote": "Бухгалтер готовит выгрузку по утверждённому перечню полей.",
    }

    # Загружаем новую редакцию регламента, где п. 4.2 изменился и добавился п. 4.3.
    store.upload_markdown(SYNTHETIC_REGULATION_V2, version="training-v2")

    # Переоткрываем хранилище и проверяем оба требования приёмки:
    reopened = RegulationStore(embedder=LocalHashEmbedder(), persist_dir=data_dir)
    # 1. Новая версия доступна поиску по умолчанию.
    new_hits = reopened.search("отправка отчёта в Банк России", top_k=1)
    assert new_hits[0].regulation_version == "training-v2"
    assert new_hits[0].clause_id == "4.3"

    # 2. Старая карточка по-прежнему открывает исходный дословный текст п. 4.2 из training-v1.
    historical_clause = reopened.get_clause(
        saved_card["regulation_version"],
        saved_card["clause_id"],
    )
    assert historical_clause is not None
    assert historical_clause.text == saved_card["clause_quote"]
    assert "Вид операции" not in historical_clause.text


def test_initial_indexing_write_failure_raises_regulation_indexing_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Регрессия P2 (store.py:202): сбой первой записи статуса 'indexing' даёт RegulationIndexingError."""
    data_dir = tmp_path / "initial_write_fail_dir"
    store = RegulationStore(embedder=LocalHashEmbedder(), persist_dir=data_dir)
    store.upload_markdown(SYNTHETIC_REGULATION_V1, version="training-v1")

    def fail_immediately(_versions) -> None:
        raise OSError("Read-only filesystem")

    monkeypatch.setattr(store, "_write_registry_unlocked", fail_immediately)

    with pytest.raises(RegulationIndexingError, match="Read-only filesystem"):
        store.upload_markdown(SYNTHETIC_REGULATION_V2, version="training-v2")

    # Прежняя версия остаётся активной и доступной для поиска.
    assert store.get_active_version() is not None
    assert store.get_active_version().version == "training-v1"
    assert store.search("перечень полей выгрузки", top_k=1)[0].regulation_version == "training-v1"
