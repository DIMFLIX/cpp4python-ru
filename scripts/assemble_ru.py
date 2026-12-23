"""Build the Russian edition from validated translation rows and the verified EPUB."""
from collections import Counter
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile
import argparse
import os
import re

from lxml import etree as ET
from PIL import Image, ImageDraw, ImageFont

from ru_catalog import BOOK, TOKEN, TRANSLATED, WORK, X, automatic, load_catalog, normalize, read_tsv, tag

XML_LANG = '{http://www.w3.org/XML/1998/namespace}lang'
XH = f'{{{X}}}'
DC = '{http://purl.org/dc/elements/1.1/}'
OPF = '{http://www.idpf.org/2007/opf}'
NCX = '{http://www.daisy.org/z3986/2005/ncx/}'
TITLE = 'C++ для программистов на Python'
CREATORS = 'Джан Пирс и Брэд Миллер'
ANSWERS = 'Ответы к заданиям'
CHAPTERS = (
    'Введение в C++ для программистов на Python',
    'Простые типы данных C++',
    'Управляющие конструкции',
    'Функции',
    'Типы-коллекции',
    'Ввод и вывод',
    'Обработка исключений',
    'Графика в C++',
)
TRANSLATOR_NOTES = {
    'ch03-009': (
        'В оригинале if назван функцией. На самом деле if — условный оператор. Круглые скобки — часть его синтаксиса; к типу bool приводится условие, а не сам оператор.',
        'https://eel.is/c++draft/stmt.if',
    ),
    'ch06-018': (
        'Закрытие потока не дописывает в файл специальную метку EOF. При закрытии буфер вывода сбрасывается, если в нём остались данные.',
        'https://eel.is/c++draft/filebuf.members',
    ),
    'ch06-040': (
        'Метод eof() проверяет флаг eofbit в состоянии потока, а не специальную метку в файле. Достигнув конца файла, файловый поток не начинает читать соседний файл. В примерах ниже надёжнее проверять результат операции чтения, как во втором цикле.',
        'https://eel.is/c++draft/iostate.flags',
    ),
    'ch06-042': (
        'Присваивание вместо сравнения не всегда даёт true. Например, если x — int, то условие if (x = 0) присвоит x ноль и даст false. Для проверки на равенство нужен оператор ==.',
        'https://eel.is/c++draft/expr.assign',
    ),
    'ch07-013': (
        'В этом абзаце оригинал упоминает except. В C++ используется try … catch; except — ключевое слово Python.',
        'https://eel.is/c++draft/except.pre',
    ),
}
NUMBERING = re.compile(r'^\d+(?:\.\d+)*\.\s+')
CYR = re.compile(r'[А-Яа-яЁё]')
PROSE_PRE = 'In other words, varN and *ptrN (note the asterisk in front!) reference the same value in the code above.'
OUTPUT = WORK.parent / 'dist/cpp-for-python-programmers-ru.epub'


def read_parts(group):
    single = TRANSLATED / f'{group}.tsv'
    parts = [single] if single.exists() else sorted(TRANSLATED.glob(f'{group}.*part-*.tsv'))
    values = {}
    for part in parts:
        rows = read_tsv(part)
        if overlap := rows.keys() & values.keys():
            raise ValueError(f'{part.name}: duplicate IDs {sorted(overlap)}')
        values.update(rows)
    return values


def load_translations(units, *, status_only=False):
    override = WORK / 'review.tsv'
    replacements = read_tsv(override) if override.exists() else {}
    all_rows, errors = {}, []
    for group in dict.fromkeys(unit.group for unit in units.values()):
        needed = {k for k,u in units.items() if u.group == group and automatic(u.source) is None}
        rows = read_parts(group)
        missing = sorted(needed - rows.keys())
        extra = sorted(rows.keys() - needed)
        mismatch = []
        for ident in rows.keys() & needed:
            source = units[ident].source
            value = replacements.get(ident, rows[ident])
            if Counter(TOKEN.findall(source)) != Counter(TOKEN.findall(value)):
                mismatch.append(ident)
            elif not TOKEN.sub('', value).strip():
                mismatch.append(ident)
            all_rows[ident] = value
        print(f'{group}: {len(needed)-len(missing)}/{len(needed)}; extra={len(extra)}, token errors={len(mismatch)}',
              f'missing={missing[:6]}' if missing else '', f'extra={extra[:6]}' if extra else '', f'tokens={sorted(mismatch)}' if mismatch else '')
        if missing or extra or mismatch:
            errors.append((group, missing, extra, mismatch))
    print('Translated input rows:', len(all_rows))
    if errors and not status_only:
        raise ValueError(f'Incomplete translation: {errors}')
    if replacements.keys() - all_rows.keys() and not status_only:
        raise ValueError(f'Unknown override IDs: {replacements.keys() - all_rows.keys()}')
    return all_rows


def text(element):
    return normalize(''.join(element.itertext()))


def first_heading(element):
    return next(n for n in element.iter() if re.fullmatch(r'h[1-6]', tag(n)))


def reorder_index(doc):
    body = doc.xpath('//*[@id="genindex"]')[0]
    groups = {'Символы': [], 'Русские термины': [], 'Идентификаторы': []}
    # Keep all pre-existing internal anchors, including the original Latin grouping IDs.
    for item in list(body):
        if tag(item) == 'h2':
            item.tag = XH + 'span'
            item.text = None
        elif tag(item) == 'ul':
            for entry in list(item):
                group = 'Русские термины' if CYR.match(text(entry)) else ('Символы' if not text(entry)[0].isalnum() else 'Идентификаторы')
                groups[group].append(entry)
            body.remove(item)
    for label, entries in groups.items():
        ET.SubElement(body, XH + 'h2').text = label
        listing = ET.SubElement(body, XH + 'ul', attrib={'class': 'index-list'})
        listing.extend(sorted(entries, key=lambda n: text(n).casefold().replace('ё', 'е~')))


def cover_bytes():
    w, h = 1080, 1450
    image = Image.new('RGB', (w, h), '#f8f6ef')
    draw = ImageDraw.Draw(image)
    candidates = [Path(os.environ['LIBERATION_FONT_DIR'])] if 'LIBERATION_FONT_DIR' in os.environ else [
        Path('/usr/share/fonts/truetype/liberation'),
        Path('/usr/share/fonts/truetype/liberation2'),
        Path('/usr/share/fonts/liberation-fonts'),
        Path('/usr/share/fonts/TTF'),
    ]
    font_root = next((p for p in candidates if (p / 'LiberationSans-Regular.ttf').is_file()), None)
    if font_root is None:
        raise SystemExit('Install the Liberation fonts or set LIBERATION_FONT_DIR to their directory.')

    def label(x, y, copy, size, family='Sans-Bold', tone='#181818', bound=850):
        while size > 10:
            font = ImageFont.truetype(str(font_root / ('Liberation' + family + '.ttf')), size)
            if draw.textlength(copy, font=font) <= bound:
                draw.text((x, y), copy, font=font, fill=tone)
                return
            size -= 1
        raise ValueError(copy)

    draw.rectangle((60,60,w-60,h-60), outline='#292929', width=3)
    label(112, 152, 'ПЕРЕХОД С PYTHON НА C++', 39, 'Mono-Regular', '#454545')
    draw.line((112,230,w-112,230), fill='#353535', width=3)
    label(101, 268, 'C++', 302, bound=870)
    label(110, 619, 'для программистов', 98)
    label(110, 743, 'на Python', 117)
    draw.line((112,925,w-112,925), fill='#353535', width=3)
    label(112, 987, CREATORS, 50, 'Sans-Regular')
    draw.rounded_rectangle((111,1101,806,1199), radius=12, fill='#ebe8de')
    label(135, 1130, '>>> print("Hello World!")', 41, 'Mono-Regular', '#333333')
    label(112, 1277, 'НЕОФИЦИАЛЬНЫЙ РУССКИЙ ПЕРЕВОД', 30, 'Mono-Regular', '#414141')
    out = BytesIO()
    image.save(out, format='JPEG', quality=88, optimize=True)
    return out.getvalue()


def rebuild():
    docs, units = load_catalog()
    rows = load_translations(units)
    for key, unit in units.items():
        value = automatic(unit.source)
        unit.apply(value if value is not None else rows[key])
    for key, (copy, link) in TRANSLATOR_NOTES.items():
        note = ET.Element(XH+'p', attrib={'class':'translator-note'})
        ET.SubElement(note, XH+'strong').text = 'Примечание к переводу. '
        note[-1].tail = copy + ' '
        ET.SubElement(note, XH+'a', href=link).text = 'См. рабочий проект стандарта C++.'
        units[key].node.addnext(note)
    for doc in docs.values():
        doc.set('lang', 'ru')
        doc.set(XML_LANG, 'ru')

    early = docs['chapter-02.xhtml']
    prose_block = [n for n in early.iter(XH + 'pre') if text(n) == PROSE_PRE]
    if len(prose_block) != 1:
        raise ValueError('Expected a single non-code prose block in chapter 2')
    prose = prose_block[0]
    prose.tag = XH + 'p'
    prose.attrib.pop('class', None)
    prose.text = 'Иными словами, в примере выше переменная '
    ET.SubElement(prose, XH + 'code').text = 'varN'
    prose[-1].tail = ' и выражение '
    ET.SubElement(prose, XH + 'code').text = '*ptrN'
    prose[-1].tail = ' (обратите внимание на звёздочку) обращаются к одному и тому же значению.'
    for img in docs['chapter-06.xhtml'].iter(XH + 'img'):
        img.set('alt', {'images/Read_Open.jpg':'Открытие файла для чтения', 'images/Write_Open.jpg':'Открытие файла для записи'}[img.get('src')])

    book_answers = docs['answers.xhtml']
    book_answers.find(XH+'head/'+XH+'title').text = ANSWERS
    first_heading(book_answers).text = ANSWERS
    book_answers.xpath('//*[@id="answers"]/x:p', namespaces={'x': X})[0].text = 'Попробуйте решить задание, прежде чем смотреть ответ. По ссылке можно вернуться к исходному вопросу.'
    # Preserve the answer in the edition of record; distinguish it from current C++ behavior.
    eof_answer, = book_answers.xpath('//*[@id="answer-6-2"]')
    clarification = ET.Element(XH+'p', attrib={'class':'translator-note'})
    ET.SubElement(clarification, XH+'strong').text = 'Примечание к переводу. '
    clarification[-1].tail = 'Варианты A и C отмечены как правильные в оригинале, но это ошибки: флаг конца файла не защищает от перезаписи файлов или переполнения буфера. При достижении конца файла программа обнаруживает это по состоянию входного потока и может прекратить чтение (вариант D).'
    eof_answer[0].addnext(clarification)
    for n, name in enumerate(CHAPTERS, 1):
        chapter = docs[f'chapter-{n:02d}.xhtml']
        chapter.find(XH+'head/'+XH+'title').text = f'{n}. {name}'
        first_heading(chapter).text = name
        first_heading(book_answers.xpath(f'//*[@id="answers-{n}"]')[0]).text = f'{n}. {name}'

    # EPUB nav and NCX derive from translated headings so entry links and roles stay intact.
    nav = docs['nav.xhtml']
    nav.find(XH+'head/'+XH+'title').text = 'Оглавление'
    first_heading(nav).text = 'Оглавление'
    anchors = {}
    for a in nav.iter(XH + 'a'):
        href = a.get('href')
        path, anchor = href.split('#', 1)
        label = text(a)
        target, = docs[path].xpath('//*[@id=$anchor]', anchor=unquote(anchor))
        number = NUMBERING.match(label)
        if path == 'answers.xhtml' and anchor.startswith('answers-'):
            title = f'Глава {anchor.split("-")[-1]}'
        else:
            title = text(first_heading(target))
            if number:
                title = number[0] + NUMBERING.sub('', title)
        a.text = title
        anchors[href] = title
    reorder_index(docs['index.xhtml'])

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(BOOK) as source, ZipFile(OUTPUT, 'w', compression=ZIP_DEFLATED, compresslevel=9) as dest:
        package = ET.fromstring(source.read('OEBPS/package.opf'))
        package.set(XML_LANG, 'ru')
        meta = package.find(OPF + 'metadata')
        identifier = meta.find(DC+'identifier')
        identifier.text = identifier.text.removesuffix('#offline-edition') + '#offline-edition-ru'
        meta.find(DC+'title').text = TITLE
        meta.find(DC+'language').text = 'ru'
        meta.find(DC+'rights').text = 'Неофициальный русский перевод. Текст Runestone © 2019 Janice L. Pearce и Bradley N. Miller (CC BY-NC-SA 4.0); два отдельно отмеченных листинга PreTeXt © 2018–2026 Dr. Jan Pearce (CC BY-SA 4.0).'
        ET.SubElement(meta, DC+'description').text = 'Учебник Джан Пирс и Брэда Миллера для тех, кто знает Python и начинает изучать C++. Неофициальное русское офлайн-издание Runestone.'
        meta.find(f'{OPF}meta[@property="dcterms:modified"]').text = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        ncx = ET.fromstring(source.read('OEBPS/toc.ncx'))
        ncx.set(XML_LANG, 'ru')
        ncx.find(f'{NCX}head/{NCX}meta[@name="dtb:uid"]').set('content', identifier.text)
        ncx.find(f'{NCX}docTitle/{NCX}text').text = TITLE
        for node in ncx.iter(NCX+'navPoint'):
            key = node.find(NCX+'content').get('src')
            node.find(f'{NCX}navLabel/{NCX}text').text = anchors[key]
        for item in source.infolist():
            path = item.filename
            local = path.removeprefix('OEBPS/')
            options = {'encoding':'utf-8', 'xml_declaration':True}
            if local in docs:
                payload = ET.tostring(docs[local], doctype='<!DOCTYPE html>', **options)
            elif local == 'package.opf':
                payload = ET.tostring(package, **options)
            elif local == 'toc.ncx':
                payload = ET.tostring(ncx, **options)
            elif local == 'images/cover.jpg':
                payload = cover_bytes()
            elif local == 'book.css':
                payload = source.read(path) + b'\n.translator-note { border-left: 1px solid #888; padding-left: .65em; font-size: .93em; }\n'
            else:
                payload = source.read(path)
            dest.writestr(path, payload, compress_type=ZIP_STORED if path == 'mimetype' else ZIP_DEFLATED)
    print(f'{OUTPUT.name}: {OUTPUT.stat().st_size} bytes; {len(anchors)} Russian TOC links, {len(rows)} translated prose segments')


def normalize_link(base, href):
    from posixpath import dirname, join, normpath
    url = urlsplit(href)
    if url.scheme or url.netloc:
        return None
    return (normpath(join(dirname(base), unquote(url.path))) if url.path else base), unquote(url.fragment)


def audit():
    with ZipFile(BOOK) as before, ZipFile(OUTPUT) as after:
        assert before.namelist() == after.namelist()
        assert after.testzip() is None
        assert after.infolist()[0].filename == 'mimetype' and after.infolist()[0].compress_type == ZIP_STORED
        paths = [n for n in before.namelist() if n.endswith('.xhtml')]
        old = {p:ET.fromstring(before.read(p)) for p in paths}
        new = {p:ET.fromstring(after.read(p)) for p in paths}
        ptx = ET.fromstring(after.read('OEBPS/package.opf'))
        assert ptx.find(f'{OPF}metadata/{DC}language').text == 'ru'
        assert ptx.find(f'{OPF}metadata/{DC}title').text == TITLE
        assert [el.text for el in ptx.findall(f'{OPF}metadata/{DC}creator')] == ['Jan Pearce','Brad Miller']
        assert ptx.find(f'{OPF}metadata/{DC}identifier').text.endswith('#offline-edition-ru')
        all_ids, blocks, inline, cyr = {}, 0, 0, 0
        for path in paths:
            original, result = old[path], new[path]
            assert result.get('lang') == result.get(XML_LANG) == 'ru', path
            ids = lambda doc: [e.get('id') for e in doc.iter() if e.get('id')]
            before_ids, after_ids = ids(original), ids(result)
            assert sorted(before_ids) == sorted(after_ids) and len(after_ids) == len(set(after_ids)), path
            all_ids[path] = set(after_ids)
            for attr in ('href', 'src'):
                values = lambda doc: Counter(e.get(attr) for e in doc.iter() if e.get(attr))
                expected = values(original)
                chapter = re.fullmatch(r'OEBPS/chapter-(\d\d)\.xhtml', path)
                if attr == 'href' and chapter:
                    expected.update(link for key, (_, link) in TRANSLATOR_NOTES.items() if key.startswith('ch' + chapter[1] + '-'))
                assert expected == values(result), (path, attr)
            frozen = lambda nodes: [ET.tostring(n, encoding='utf-8', with_tail=False) for n in nodes]
            original_pre = [n for n in original.iter(XH+'pre') if text(n) != PROSE_PRE]
            result_pre = list(result.iter(XH+'pre'))
            assert frozen(original_pre) == frozen(result_pre), f'Program listing changed in {path}'
            if path.endswith('chapter-02.xhtml'):
                result_inline = [n for n in result.iter(XH+'code') if not text(n.getparent()).startswith('Иными словами, в примере выше')]
            else:
                result_inline = list(result.iter(XH+'code'))
            original_inline = list(original.iter(XH+'code'))
            assert Counter(frozen(original_inline)) == Counter(frozen(result_inline)), f'Inline code changed in {path}'
            blocks += len(result_pre)
            inline += len(result_inline)
            non_code = [n for n in result.iter() if n.text and not any(tag(a) in ('pre','code','cite') for a in (n,*n.iterancestors()))]
            if '/chapter-' in path:
                char_count = sum(len(CYR.findall(n.text)) for n in non_code)
                assert char_count > 1000, (path, char_count)
                cyr += char_count
            assert not TOKEN.search(after.read(path).decode('utf-8')), f'Unresolved placeholder in {path}'
        for path, doc in new.items():
            for a in doc.iter(XH+'a'):
                local = normalize_link(path, a.get('href'))
                if local:
                    p, anchor = local
                    assert p in all_ids and (not anchor or anchor in all_ids[p]), (path, p, anchor)
        figures = [name for name in before.namelist() if name.startswith('OEBPS/images/') and not name.endswith('/cover.jpg')]
        assert len(figures) == 7 and all(before.read(f) == after.read(f) for f in figures)
        assert before.read('OEBPS/images/cover.jpg') != after.read('OEBPS/images/cover.jpg')
        toc = new['OEBPS/nav.xhtml']
        nav_links = list(toc.iter(XH+'a'))
        ncx = ET.fromstring(after.read('OEBPS/toc.ncx'))
        assert {a.get('href'):text(a) for a in nav_links} == {x.find(NCX+'content').get('src'):x.find(f'{NCX}navLabel/{NCX}text').text for x in ncx.iter(NCX+'navPoint')}
        assert len(nav_links) == 109 and len([a for a in nav_links if a.get('href').startswith('chapter-')]) == 98
        solution_jump = [a for p in paths if '/chapter-' in p for a in new[p].iter(XH+'a') if a.get('href').startswith('answers.xhtml#answer-')]
        return_jump = [a for a in new['OEBPS/answers.xhtml'].iter(XH+'a') if a.get('href').startswith('chapter-')]
        assert len(solution_jump) == len(return_jump) == 59
        assert all(text(a) == 'Смотреть ответ' for a in solution_jump)
        assert all(text(a) == 'Назад к заданию' for a in return_jump)
        print(f'Verified: 8 Russian chapters, {cyr} Cyrillic characters in their prose nodes, 98 chapter/section links, 59 exercise/answer pairs, seven unchanged figures, {blocks} unchanged program blocks and {inline} unchanged inline-code elements.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('status','build','audit'))
    cmd = parser.parse_args().command
    if cmd == 'status':
        _, units = load_catalog()
        load_translations(units, status_only=True)
    elif cmd == 'build':
        rebuild()
        audit()
    else:
        audit()


if __name__ == '__main__':
    main()
