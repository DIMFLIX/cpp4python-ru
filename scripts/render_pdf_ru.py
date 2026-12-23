"""Make the optional Russian fixed-layout PDF from the validated Russian EPUB."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote, unquote, urlsplit
from zipfile import ZipFile
import os
import re

from lxml import etree as ET
import pymupdf
from playwright.sync_api import sync_playwright

from assemble_ru import CREATORS, OPF, OUTPUT, TITLE, XH, audit

ROOT = Path(__file__).resolve().parent.parent
PDF = OUTPUT.with_suffix('.pdf')
CHROME = os.environ.get('CHROMIUM_PATH')


def without_namespaces(node):
    node.tag = ET.QName(node.tag).localname
    for name in list(node.attrib):
        if name.startswith('{'):
            del node.attrib[name]
    for child in node:
        without_namespaces(child)


def make_html(z, directory):
    opf = ET.fromstring(z.read('OEBPS/package.opf'))
    items = {el.get('id'): el.get('href') for el in opf.find(OPF+'manifest')}
    spine = [items[item.get('idref')] for item in opf.find(OPF+'spine')]
    docs = {name:ET.fromstring(z.read('OEBPS/' + name)) for name in spine}
    h = ET.Element('html', lang='ru')
    head = ET.SubElement(h, 'head')
    ET.SubElement(head, 'meta', charset='utf-8')
    ET.SubElement(head, 'title').text = TITLE
    ET.SubElement(head, 'style').text = z.read('OEBPS/book.css').decode('utf-8') + '\n' + (ROOT/'print.css').read_text(encoding='utf-8')
    body = ET.SubElement(h, 'body')
    names = {el.get('id') for doc in docs.values() for el in doc.iter() if el.get('id')}
    for name in spine:
        part, = docs[name].find(XH+'body')
        part = deepcopy(part)
        without_namespaces(part)
        for a in part.iter('a'):
            dest = urlsplit(a.get('href'))
            if not dest.scheme and not dest.netloc:
                fragment = unquote(dest.fragment)
                assert fragment in names, (name, a.attrib)
                a.set('href', '#' + quote(fragment, safe='-_.'))
        for im in part.iter('img'):
            path = im.get('src')
            target = directory / path
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(z.read('OEBPS/' + path))
            im.set('src', target.as_uri())
        body.append(part)
    page = directory / 'book.html'
    page.write_bytes(ET.tostring(h, method='html', encoding='utf-8', doctype='<!doctype html>'))
    return page


def render():
    audit()
    with TemporaryDirectory() as d, ZipFile(OUTPUT) as z, sync_playwright() as playwright:
        directory = Path(d)
        html = make_html(z, directory)
        raw = directory / 'rendered.pdf'
        with playwright.chromium.launch(executable_path=CHROME) as browser:
            page = browser.new_page(viewport={'width':410, 'height':550})
            outside = []
            def stop_remote(route):
                outside.append(route.request.url)
                route.abort()
            page.route('http://**/*', stop_remote)
            page.route('https://**/*', stop_remote)
            page.goto(html.as_uri(), wait_until='load')
            page.emulate_media(media='print')
            page.evaluate('document.fonts.ready')
            assert page.locator('article.book-part').count() == 8 and page.locator('pre').count() == 153
            assert page.evaluate('[...document.images].every(i => i.naturalWidth > 0)') and not outside
            page.pdf(path=raw, prefer_css_page_size=True, print_background=True, tagged=True, outline=True)
            print(f'Chromium {browser.version}: rendered Russian EPUB content')
        with pymupdf.open(raw) as rendered:
            meta = rendered.metadata
            meta.update(title=TITLE, author=CREATORS, subject='Неофициальный русский перевод учебника Runestone',
                        keywords='C++, Python, Runestone, учебник, Kindle')
            rendered.set_metadata(meta)
            rendered.save(PDF, deflate=True)


def check():
    with pymupdf.open(PDF) as pdf:
        assert pdf.metadata['title'] == TITLE and pdf.metadata['author'] == CREATORS
        assert not pdf.is_encrypted
        chapters, empty, bad, overflow = [], [], [], []
        images_total = internal = 0
        dests = pdf.resolve_names()
        first_code = None
        for i, page in enumerate(pdf, 1):
            assert abs(page.rect.width - 306) < 2 and abs(page.rect.height - 411) < 2, page.rect
            copy = page.get_text()
            if n := re.search(r'\bГЛАВА\s+0([1-8])\b', copy):
                chapters.append((int(n[1]),i))
            if '#include <iostream>' in copy and first_code is None:
                first_code = i
            images = page.get_image_info()
            images_total += len(images)
            if not images and not re.sub(r'[\s\d]', '', copy):
                empty.append(i)
            for block in page.get_text('dict')['blocks']:
                if block['type'] == 0:
                    for line in block['lines']:
                        if line['bbox'][0] < 18 or line['bbox'][2] > page.rect.width - 18:
                            overflow.append((i,line['bbox'], ''.join(s['text'] for s in line['spans'])))
            for link in page.get_links():
                if link['kind'] in (pymupdf.LINK_NAMED,pymupdf.LINK_GOTO):
                    internal += 1
                    n = link.get('page', -1)
                    if not 0 <= n < pdf.page_count or (link['kind'] == pymupdf.LINK_NAMED and dests.get(link.get('nameddest'),{}).get('page') != n):
                        bad.append((i,link))
        assert not empty and not bad and not overflow, (empty,bad,overflow[:12])
        assert [n for n,_ in chapters] == list(range(1,9)), chapters
        assert images_total == 8 and first_code and internal > 250, (images_total, first_code, internal)
        outline = pdf.get_toc()
        assert len(outline) > 100 and any('Ответы к заданиям' in title for _,title,_ in outline)
        print(f'PDF: {pdf.page_count} pages, 8 chapters {chapters}, {images_total} images including cover, {internal} validated named/internal links, {len(outline)} outline entries. Code on page {first_code}; no clipped or blank pages.')

if __name__ == '__main__':
    render()
    check()
