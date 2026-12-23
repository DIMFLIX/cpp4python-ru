import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from playwright.sync_api import sync_playwright

from assemble_ru import OUTPUT

source = OUTPUT.resolve()
chrome = os.environ.get('CHROMIUM_PATH')
with TemporaryDirectory() as d, ZipFile(source) as epub, sync_playwright() as playwright:
    epub.extractall(d)
    book = Path(d) / 'OEBPS'
    with playwright.chromium.launch(executable_path=chrome) as browser:
        page = browser.new_page(viewport={'width': 360, 'height': 540})
        page.route('http://**/*', lambda r: r.abort())
        page.route('https://**/*', lambda r: r.abort())
        page.goto((book / 'nav.xhtml').as_uri())
        assert page.locator('html').get_attribute('lang') == 'ru'
        assert page.get_by_role('heading', name='Оглавление').count() == 1
        assert page.locator('nav > ol > li > a[href^="chapter-"]').count() == 8
        page.locator('nav a[href="chapter-01.xhtml#introcpp-firstcppprogram"]').click()
        assert '#include <iostream>' in page.locator('[id$="--hellocppstd"] pre').text_content()
        question = page.locator('[id$="--mc_comment"]')
        question.get_by_role('link', name='Смотреть ответ').click()
        target = page.evaluate('location.hash.substring(1)')
        answer = page.locator('#' + target)
        assert 'Правильный вариант: C.' in answer.inner_text()
        answer.get_by_role('link', name='Назад к заданию').click()
        assert page.evaluate('location.hash.endsWith("--mc_comment")')
        chapters = [f'chapter-{i:02d}.xhtml' for i in range(1,9)]
        tested = 0
        for width in (320, 360, 600):
            page.set_viewport_size({'width':width,'height':540})
            for name in ['cover.xhtml', 'nav.xhtml', 'about.xhtml', *chapters, 'answers.xhtml', 'index.xhtml']:
                page.goto((book / name).as_uri())
                measured = page.evaluate('''() => ({width:document.documentElement.scrollWidth,viewport:innerWidth,overflow:[...document.querySelectorAll('pre')].filter(x=>x.scrollWidth > x.clientWidth + 1).length,missing:[...document.images].filter(i=>!i.naturalWidth).length})''')
                assert measured['width'] <= measured['viewport'] + 1 and not measured['overflow'] and not measured['missing'], (name, width, measured)
                tested += 1
        print(f'Chromium {browser.version}: {tested} viewport/page combinations, no horizontal overflow or missing figures. Navigation: Russian TOC → lesson → answer → question.')
