# Сборка и правки

Запускайте команды из корня репозитория. Сборка проверена на Linux с Python 3.13. Нужен установленный набор шрифтов **Liberation Sans/Mono** для обложки; для PDF нужен также Liberation Serif.

## Редактирование

1. Найдите фразу в `ru/translated/chNN.tsv`. В `ru/source/chNN.tsv` находится её английский оригинал под тем же ID. В конце таблицы каждой главы находятся ответы к её заданиям. В `front.tsv` — сведения об издании, в `index.tsv` — предметный указатель.
2. Сохраните исходный ID, табуляцию и все маркеры `[[1]]`, `[[1+]]`, `[[1-]]` и т. п. Маркеры защищают код, номера разделов, ссылки и форматирование. Не разбивайте ячейку перевода на несколько строк. Не заменяйте пример кода ради правки перевода.
3. Пересоберите книгу. Сборщик проверит полноту перевода, соответствие маркеров, идентичность листингов и иллюстраций, а также внутренние ссылки и ответы к заданиям.

## EPUB

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/ru_catalog.py check
python scripts/assemble_ru.py build
```

В Debian/Ubuntu подойдёт пакет `fonts-liberation` или `fonts-liberation2` в зависимости от версии дистрибутива. Если шрифты лежат нестандартно, задайте `LIBERATION_FONT_DIR` — путь к каталогу с `LiberationSans-Regular.ttf`, `LiberationSans-Bold.ttf` и `LiberationMono-Regular.ttf`. Входной `upstream/cpp-for-python-programmers.epub` уже включён: сборка не требует скачивать книгу или подключать сторонний сервис. Файл результата — `dist/cpp-for-python-programmers-ru.epub`. Готовые EPUB и PDF публикуются в GitHub Releases; сам каталог `dist/` в Git не входит.

Запустите [EPUBCheck](https://www.w3.org/publishing/epubcheck/) отдельно, например `java -jar /path/to/epubcheck.jar dist/cpp-for-python-programmers-ru.epub`. Для проверки уже собранного файла без перезаписи: `python scripts/assemble_ru.py audit`.

## PDF и проверка узких экранов

```sh
python -m pip install -r requirements-pdf.txt
python -m playwright install chromium
python scripts/verify_reflow_ru.py
python scripts/render_pdf_ru.py
```

Для запуска браузера нужны системные библиотеки [Playwright](https://playwright.dev/python/docs/browsers#install-system-dependencies). Вместо его Chromium можно указать свой Chromium или Chrome через `CHROMIUM_PATH`. Результат — `dist/cpp-for-python-programmers-ru.pdf`; скрипт проверяет оглавление, ссылки, текст и размеры страниц. Дата сборки, метаданные PDF и детали вёрстки могут различаться между системами.
