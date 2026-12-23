"""Extract and reinsert visible book prose without exposing program text to translators."""
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
import re
from zipfile import ZipFile

from lxml import etree as ET

BASE = Path(__file__).resolve().parent.parent
BOOK = BASE / 'upstream/cpp-for-python-programmers.epub'
WORK = BASE / 'ru'
JOBS = WORK / 'source'
TRANSLATED = WORK / 'translated'
X = 'http://www.w3.org/1999/xhtml'
E = 'http://www.idpf.org/2007/ops'
TOKEN = re.compile(r'\[\[(\d+)([+-]?)\]\]')
LATIN = re.compile(r'[A-Za-z]')
SPACE = re.compile(r'\s+')
HEADINGS = {f'h{i}' for i in range(1, 7)}
BLOCKS = HEADINGS | {'p', 'dt', 'dd', 'li', 'caption', 'figcaption', 'th', 'td', 'title'}
INLINE = {'a', 'span', 'strong', 'em', 'code', 'b', 'i', 'br', 'sub', 'sup', 'kbd', 'samp', 'var', 'img', 'cite'}
AUTO = {
    'Quick check': 'Проверьте себя',
    'Matching exercise': 'Задание на соответствие',
    'Put the code in order': 'Расставьте фрагменты кода по порядку',
    'Fill in the blank': 'Заполните пропуск',
    'Find the error': 'Найдите ошибку',
    'See answer': 'Смотреть ответ',
    'Back to exercise': 'Назад к заданию',
    'Column A': 'Столбец A',
    'Column B': 'Столбец B',
    'C++': 'C++',
    'Python': 'Python',
    'C-Turtle': 'C-Turtle',
    'CTurtle': 'CTurtle',
    'Illustration': 'Иллюстрация',
}


def tag(node):
    return ET.QName(node).localname


def normalize(text):
    return SPACE.sub(' ', text).strip()


def automatic(key):
    if key in AUTO:
        return AUTO[key]
    if match := re.fullmatch(r'(CHAPTER|Chapter) (\d+)', key):
        return ('ГЛАВА ' if match[1] == 'CHAPTER' else 'Глава ') + match[2]
    if match := re.fullmatch(r'(\d+\.\d+ · )(.+)', key):
        if match[2] in AUTO:
            return match[1] + AUTO[match[2]]
    if match := re.fullmatch(r'\[\[1\+\]\](.*)\[\[1-\]\]', key):
        value = automatic(match[1])
        if value is not None:
            return '[[1+]]' + value + '[[1-]]'
    if match := re.fullmatch(r'Sample input: (.*)', key):
        return 'Пример ввода: ' + match[1]
    if match := re.fullmatch(r'(Correct option|Correct options): ([A-E, ]+\.)', key):
        return ('Правильный вариант: ' if match[1] == 'Correct option' else 'Правильные варианты: ') + match[2]
    return None


@dataclass
class Unit:
    id: str
    group: str
    source: str
    node: ET._Element
    tokens: dict
    attribute: str | None = None

    def apply(self, translation):
        if self.attribute:
            self.node.set(self.attribute, translation)
            return
        expected = Counter(TOKEN.findall(self.source))
        actual = Counter(TOKEN.findall(translation))
        if expected != actual:
            raise ValueError(f'{self.id}: token mismatch {expected - actual=} {actual - expected=}')
        for child in list(self.node):
            self.node.remove(child)
        self.node.text = None
        stack = [(None, self.node)]

        def append(value):
            top = stack[-1][1]
            if len(top):
                previous = top[-1]
                previous.tail = (previous.tail or '') + value
            else:
                top.text = (top.text or '') + value

        end = 0
        for m in TOKEN.finditer(translation):
            append(translation[end:m.start()])
            n, action = m.groups()
            if action == '-':
                if stack[-1][0] != n:
                    raise ValueError(f'{self.id}: misnested closing token {m[0]}')
                stack.pop()
            else:
                child = deepcopy(self.tokens[n])
                child.tail = None
                if action == '+':
                    for inner in list(child):
                        child.remove(inner)
                    child.text = None
                stack[-1][1].append(child)
                if action == '+':
                    stack.append((n, child))
            end = m.end()
        if len(stack) != 1:
            raise ValueError(f'{self.id}: unclosed token')
        append(translation[end:])


def get_fragment(node):
    pieces = []
    tokens = {}

    def visit(element):
        pieces.append(element.text or '')
        for c in element:
            name = tag(c)
            assert name in INLINE, name
            n = str(len(tokens) + 1)
            tokens[n] = c
            ctext = ''.join(c.itertext())
            frozen = name in {'code', 'kbd', 'samp', 'var', 'br', 'img', 'cite'} or c.get('class') == 'section-number'
            frozen |= name == 'a' and bool(re.fullmatch(r'https?://\S+|\S+@\S+', ctext.strip()))
            frozen |= name == 'span' and not ctext.strip()
            if frozen:
                pieces.append(f'[[{n}]]')
            else:
                pieces.append(f'[[{n}+]]')
                visit(c)
                pieces.append(f'[[{n}-]]')
            pieces.append(c.tail or '')
    visit(node)
    return normalize(''.join(pieces)), tokens


def load_catalog():
    with ZipFile(BOOK) as z:
        docs = {n.removeprefix('OEBPS/'): ET.fromstring(z.read(n)) for n in z.namelist() if n.endswith('.xhtml')}
    units = {}
    counts = Counter()
    missing = []

    def add(group, node, value, tokens=None, attr=None):
        if not LATIN.search(value):
            return
        counts[group] += 1
        i = f'{group}-{counts[group]:03d}'
        units[i] = Unit(i, group, value, node, tokens or {}, attr)

    def walk(node, group, container_ok=False):
        name = tag(node)
        if name in {'pre', 'script', 'style'}:
            return
        if name == 'img' and node.get('alt'):
            add(group, node, node.get('alt'), attr='alt')
            return
        if (name in BLOCKS or container_ok) and all(tag(d) in INLINE for d in node.iterdescendants()):
            value, tokens = get_fragment(node)
            add(group, node, value, tokens)
            return
        if LATIN.search(node.text or ''):
            missing.append((group, name, normalize(node.text)))
        for c in node:
            walk(c, group, container_ok=tag(c) in INLINE and tag(c) != 'img')
            if LATIN.search(c.tail or ''):
                missing.append((group, name, 'tail:' + normalize(c.tail)))

    ans = docs['answers.xhtml']
    for i in range(1, 9):
        group = f'ch{i:02d}'
        walk(docs[f'chapter-{i:02d}.xhtml'], group)
        sec = ans.xpath(f'//*[@id="answers-{i}"]')[0]
        walk(sec, group)
    for name, group in [('about.xhtml', 'front'), ('index.xhtml', 'index'), ('cover.xhtml', 'front')]:
        walk(docs[name], group)
    assert not missing, missing
    return docs, units


def prepare():
    _, units = load_catalog()
    JOBS.mkdir(parents=True, exist_ok=True)
    TRANSLATED.mkdir(parents=True, exist_ok=True)
    for group in dict.fromkeys(u.group for u in units.values()):
        todo = [u for u in units.values() if u.group == group and automatic(u.source) is None]
        with (JOBS / f'{group}.tsv').open('w', encoding='utf-8', newline='\n') as out:
            for unit in todo:
                out.write(f'{unit.id}\t{unit.source}\n')
        print(f'{group}: {len(todo)} segments, {sum(len(u.source.split()) for u in todo)} words, {sum(len(u.source) for u in todo)} chars')
    print(f'{len(units)} segments including shared strings')


def read_tsv(path):
    rows = {}
    for i, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
        if not line.strip():
            continue
        if '\t' not in line:
            raise ValueError(f'{path.name}:{i}: expected an ID and a tab')
        identifier, value = line.split('\t', 1)
        if not value.strip() or identifier in rows or '\t' in value:
            raise ValueError(f'{path.name}:{i}: empty/bad value or duplicate {identifier}')
        rows[identifier] = value.strip()
    return rows


def verify_groups(groups=None):
    _, all_units = load_catalog()
    totals = {}
    for group in groups or dict.fromkeys(u.group for u in all_units.values()):
        needed = {k:u for k,u in all_units.items() if u.group == group and automatic(u.source) is None}
        rows = read_tsv(TRANSLATED / f'{group}.tsv')
        if needed.keys() != rows.keys():
            raise ValueError(f'{group}: missing {sorted(needed.keys()-rows.keys())}; unexpected {sorted(rows.keys()-needed.keys())}')
        for i, value in rows.items():
            if TOKEN.sub('', value).strip() == '':
                raise ValueError(f'{i}: no translated prose')
            needed[i].apply(value)
        totals[group] = len(rows)
    return totals


if __name__ == '__main__':
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == 'check':
        print(verify_groups(sys.argv[2:] or None))
    else:
        prepare()
