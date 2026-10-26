"""Docker-only static prototype render/check; never connects to an application."""
import asyncio
import base64
import hashlib
import importlib.util
import json
import re
import sys
import unicodedata
from copy import deepcopy
from html import escape
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import fitz
from PIL import Image
from playwright.async_api import async_playwright

ROOT = Path('/repo')
OUT = Path('/output')
LAYOUT = {'lead': 'article-02', 'back_main': 'article-01', 'back_support': 'article-10'}
ISSUE = Path('deployment/print-weekly/issue.json')
EDITORIAL = ROOT / 'backend/newsletter/editorial.py'
# The print job needs the stdlib-only module, not newsletter.__init__/FastAPI.
spec = importlib.util.spec_from_file_location('print_editorial', EDITORIAL)
editorial = importlib.util.module_from_spec(spec)
spec.loader.exec_module(editorial)
DICTIONARIES = editorial.load_dictionaries()
DISCLAIMER = 'هذه النشرة لا تحل محل توصيات الجهات الصحية المختصة.'
LOGO = ROOT / 'docs/brand/Logov2/nobg/logos/logo-512-512x512.png'
OMITTED_PRINT_CAPTION = 'رسم توضيحي مولّد بالذكاء الاصطناعي'

# Range boxes catch overflowing text even when its parent has a fixed height.
GEOMETRY = r"""() => {
  const errors = [], mm = 96 / 25.4;
  const inside = (r, b) => r.left >= b.left - 1 && r.right <= b.right + 1 &&
    r.top >= b.top - 1 && r.bottom <= b.bottom + 1;
  const overlaps = (a,b) => Math.min(a.right,b.right)-Math.max(a.left,b.left)>1 &&
    Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>1;
  const sheets = [...document.querySelectorAll('.sheet')];
  if (sheets.length !== 2) errors.push('exactly two sheets required');
  if(document.querySelectorAll('.headlines.sixcol > .brief').length!==5 ||
     !document.querySelector('.headlines.sixcol > .surveillance[data-slot="F-surveillance"]') ||
     document.querySelectorAll('.knowledge.sixcol > .knowledge-item').length!==5)
    errors.push('missing six-column supporting layout');
  for (const sheet of sheets) {
    const b = sheet.getBoundingClientRect();
    if (Math.abs(b.width/mm-279) > .1 || Math.abs(b.height/mm-432) > .1)
      errors.push('incorrect paper dimensions');
    const safe = {left:b.left+14*mm, right:b.right-14*mm,
      top:b.top+14*mm, bottom:b.bottom-14*mm};
    for (const slot of sheet.querySelectorAll('[data-slot]')) {
      const box = slot.getBoundingClientRect(), name = slot.dataset.slot;
      if (!inside(box, safe)) errors.push(name + ': outside safe area');
      for (const el of [slot, ...slot.querySelectorAll('*')]) {
        if (!inside(el.getBoundingClientRect(), box)) errors.push(name + ': element overflow');
        const style = getComputedStyle(el);
        if ((el.tagName !== 'IMG' && ['hidden', 'clip'].includes(style.overflow)) || style.textOverflow === 'ellipsis' ||
             style.webkitLineClamp !== 'none' || style.transform !== 'none' || style.zoom !== '1')
          errors.push(name + ': clipping/shrinking forbidden');
      }
      const walker = document.createTreeWalker(slot, NodeFilter.SHOW_TEXT);
      while (walker.nextNode()) {
        if (!walker.currentNode.textContent.trim()) continue;
        const range = document.createRange(); range.selectNodeContents(walker.currentNode);
        for (const r of range.getClientRects())
          if (!inside(r, box)) errors.push(name + ': text overflow; shorten/rearrange explicitly');
      }
    }
    const modules = [...sheet.querySelectorAll('[data-slot]')];
    for (let i=0;i<modules.length;i++) for (const other of modules.slice(i+1)) {
      const a=modules[i];
      if (!a.contains(other) && !other.contains(a) && overlaps(a.getBoundingClientRect(),other.getBoundingClientRect()))
        errors.push(a.dataset.slot + '/' + other.dataset.slot + ': overlapping modules');
    }
    // Compare actual ink ranges, not paragraph boxes: a floated image may legally
    // occupy part of a paragraph box while its lines wrap around the photograph.
    const leaves = [...sheet.querySelectorAll('h1,h2,h3,p,figcaption,th,td,img,small.source')];
    const rects = leaves.map(el => {
      if (el.tagName === 'IMG') return [el.getBoundingClientRect()];
      const walker=document.createTreeWalker(el,NodeFilter.SHOW_TEXT), boxes=[];
      while(walker.nextNode()) { if(!walker.currentNode.textContent.trim()) continue;
        const r=document.createRange();r.selectNodeContents(walker.currentNode);boxes.push(...r.getClientRects()); }
      return boxes;
    });
    for(let i=0;i<leaves.length;i++) for(let j=i+1;j<leaves.length;j++) {
      if(leaves[i].contains(leaves[j]) || leaves[j].contains(leaves[i])) continue;
      if(rects[i].some(a=>rects[j].some(b=>overlaps(a,b))))
        errors.push('overlapping leaf text/image: '+leaves[i].tagName+'/'+leaves[j].tagName);
    }
    for(const grid of sheet.querySelectorAll('.sixcol')) {
      const s=getComputedStyle(grid), cols=s.gridTemplateColumns.split(' ').map(parseFloat), gap=parseFloat(s.columnGap);
      if(s.display!=='grid' || cols.length!==6 || cols.some(c=>Math.abs(c-cols[0])>1)) {
        errors.push('sixcol: six equal columns required'); continue;
      }
      const b=grid.getBoundingClientRect(), edges=[];
      let x=b.left+parseFloat(s.borderLeftWidth)+parseFloat(s.paddingLeft);
      for(const c of cols) {edges.push(x,x+c);x+=c+gap;}
      for(const child of grid.children) {
        const r=child.getBoundingClientRect();
        if(!edges.some(x=>Math.abs(x-r.left)<1) || !edges.some(x=>Math.abs(x-r.right)<1))
          errors.push('sixcol: misaligned child '+(child.dataset.slot||child.className));
        if(child.matches('.brief,.surveillance,.knowledge-item')) {
          const span=(r.width+gap)/(cols[0]+gap);
          const allowed=child.matches('.seasonal,.history')?[2,3]:[2];
          if(!allowed.some(n=>Math.abs(n-span)<.02)) errors.push('sixcol: incorrect supporting span');
        }
      }
      const safeLeft=b.left-sheet.getBoundingClientRect().left;
      if(Math.abs(safeLeft-14*mm)>1 || Math.abs(b.width-251*mm)>1) errors.push('sixcol: shared safe edges');
    }
  }
  if (document.querySelector('a, nav, button, video, audio, canvas, iframe, script'))
    errors.push('digital/interactive element forbidden');
  return [...new Set(errors)];
}"""

PRINT_GEOMETRY = r"""() => {
  const errors=[], front=document.querySelector('.front'), back=document.querySelector('.back');
  const rules=[document.querySelector('.headlines'),document.querySelector('.knowledge')];
  if(!front || !back || rules.some(e=>!e)) return ['missing print sections'];
  const y=rules.map((e,i)=>e.getBoundingClientRect().top-[front,back][i].getBoundingClientRect().top);
  if(Math.abs(y[0]-y[1])>1) errors.push('main separators must share y coordinate');
  const banner=document.querySelector('.week-banner'), strip=document.querySelector('.masthead');
  const logo=document.querySelector('.logo');
  if(!strip || !logo) errors.push('missing print branding');
  else {
    const b=strip.getBoundingClientRect(), r=logo.getBoundingClientRect(), mm=96/25.4;
    if(Math.abs(b.height/mm-44)>.1) errors.push('44mm masthead required');
    if(Math.abs(r.width/mm-22)>.1 || Math.abs(r.height/mm-22)>.1 ||
       logo.naturalWidth!==512 || logo.naturalHeight!==512 || getComputedStyle(logo).objectFit!=='contain')
      errors.push('bounded square Logov2 mark required');
  }
  if(!banner || !strip) errors.push('missing centered week banner');
  else {
    const a=banner.getBoundingClientRect(), b=strip.getBoundingClientRect();
    if(Math.abs((a.left+a.right)-(b.left+b.right))>2) errors.push('week banner not centered');
  }
  const number=document.querySelector('.week-number'), year=document.querySelector('.week-year');
  if(!number || !year) errors.push('missing stacked week/year');
  else {
    const n=number.getBoundingClientRect(), y=year.getBoundingClientRect(), b=strip.getBoundingClientRect();
    if(y.top<n.bottom || [n,y].some(r=>Math.abs((r.left+r.right)-(b.left+b.right))>2) ||
       [number,year].some(e=>getComputedStyle(e).textAlign!=='center')) errors.push('week/year must stack centered');
    if(parseFloat(getComputedStyle(number).fontSize)<36*96/72 ||
       parseFloat(getComputedStyle(number).fontSize)<=parseFloat(getComputedStyle(year).fontSize)) errors.push('large standalone week required');
  }
  const summary=document.querySelector('.summary-title'), opening=document.querySelector('.opening');
  if(!summary || !opening) errors.push('missing summary heading/rule');
  else {
    const s=getComputedStyle(summary), rule=getComputedStyle(opening), r=summary.getBoundingClientRect(), b=front.getBoundingClientRect();
    if(s.textAlign!=='center' || Math.abs((r.left+r.right)-(b.left+b.right))>2 ||
       r.top<strip.getBoundingClientRect().bottom || r.bottom>opening.getBoundingClientRect().top ||
       parseFloat(s.borderBottomWidth)>0 || parseFloat(rule.borderBottomWidth)<1 || ['none','hidden'].includes(rule.borderBottomStyle) ||
       opening.getBoundingClientRect().bottom>document.querySelector('.lead').getBoundingClientRect().top)
       errors.push('centered summary and separator after opening required');
  }
  for(const e of document.querySelectorAll('.opening p,.copy p:not(.source),.brief p,.knowledge-item p')) {
    const s=getComputedStyle(e);
    if(s.textAlign!=='justify' || s.textAlignLast!=='start') errors.push('body justification/natural last line required');
  }
  return errors;
}"""


def data_url(data, mime):
    return 'data:' + mime + ';base64,' + base64.b64encode(data).decode()


def text(value):
    """Standardize plain copy, then escape and isolate Latin phrases/numeric runs."""
    value = editorial.standardize_text(value, DICTIONARIES)
    pattern = r'[A-Za-z0-9]+(?:[ .,\u00a0&:/%+−–—’\'()\-]+[A-Za-z0-9]+)*%?'
    parts, end = [], 0
    for match in re.finditer(pattern, value):
        parts.extend((escape(value[end:match.start()]), '<bdi dir="ltr">' + escape(match.group()) + '</bdi>'))
        end = match.end()
    return ''.join(parts) + escape(value[end:])


def paragraphs(values):
    return ''.join('<p>' + text(value) + '</p>' for value in values)


def issue_data():
    return json.loads((ROOT / ISSUE).read_text())


def source_identity(url):
    parts = urlsplit(url)
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query)
                       if k not in {'ref', 'at_medium', 'at_campaign'} and not k.startswith('utm_')])
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ''))


def print_issue(captured):
    """Derive print selection; never rewrite the captured issue or its raw evidence."""
    issue = deepcopy(captured)
    surveillance, number, study, *_ = issue['supporting_sections']
    surveillance['title'], number['title'], study['title'] = 'رصد الاسبوع', 'رقم يهمك', 'دراسة على الماشي'
    links = [link for block in study['blocks'] for link in block.get('links', [])]
    source = next((a for a in issue['article_inventory'] if a.get('body_paragraphs')
                   and any(source_identity(a['source_url']) == source_identity(link['url']) for link in links)), None)
    if source and any(p.strip() for p in study['paragraphs']):
        study['source_url'], study['source_credit'] = source['source_url'], source['source_credit']
    else:
        study['paragraphs'], study['blocks'] = [], []
        study['source_url'], study['source_credit'] = '', ''
    study_url = source_identity(study['source_url'])
    eligible = [a for a in issue['selected_articles'] if a.get('image') and a.get('body_paragraphs')
                and source_identity(a['source_url']) != study_url]
    layout, used = {}, set()
    for slot, preferred in LAYOUT.items():
        article = next((a for a in eligible if a['id'] == preferred and a['id'] not in used), None)
        article = article or next((a for a in eligible if a['id'] not in used), None)
        assert article, 'Insufficient saved non-study articles: rebalance print layout explicitly'
        layout[slot] = article['id']
        used.add(article['id'])
    highlights = [h for h in issue['opening']['highlights']
                  if all(source_identity(link['url']) != study_url for link in h['links'])]
    used_urls = {source_identity(link['url']) for h in highlights for link in h['links']}
    used_urls.update(source_identity(a['source_url']) for a in eligible if a['id'] in used)
    for article in issue['article_inventory']:
        if len(highlights) == 5:
            break
        url = source_identity(article['source_url'])
        if url != study_url and url not in used_urls and article.get('body_paragraphs'):
            highlights.append({'title': article['title'], 'paragraphs': article['body_paragraphs'][:1],
                               'links': [{'url': article['source_url']}]})
            used_urls.add(url)
    assert len(highlights) == 5, 'Insufficient saved non-study highlights: rebalance explicitly'
    issue['opening']['highlights'] = highlights
    issue['disclaimer']['text'] = DISCLAIMER
    issue['print_layout'] = layout
    return issue


def source_credit(item, issue):
    url = item['links'][0]['url']
    article = next((a for a in issue['article_inventory'] if source_identity(a['source_url']) == source_identity(url)), None)
    return 'المصدر: ' + (article['source_credit'] if article else urlsplit(url).hostname.removeprefix('www.'))


def article_credit(article):
    return 'المصدر: ' + article['source_credit']


def compose(template=None, captured=None):
    issue = print_issue(issue_data() if captured is None else captured)
    assets = {
        'logo': (LOGO, 'image/png'),
        'text': (ROOT / 'deployment/smoke-branding/fonts/Arsenica-Arabic-Antiqua-Demibold.ttf', 'font/ttf'),
        'digits': (ROOT / 'deployment/smoke-branding/fonts/thmanyahsans-Bold.woff2', 'font/woff2'),
    }
    markup = template if template is not None else (ROOT / 'deployment/print-weekly/prototype.html').read_text()
    hashes = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in [ROOT / ISSUE, ROOT / 'deployment/print-weekly/prototype.html',
                        ROOT / 'tests/newsletter/check_print_weekly.py', EDITORIAL,
                        EDITORIAL.with_name('editorial-medical.json'), EDITORIAL.with_name('editorial-numbers.json'),
                        *(v[0] for v in assets.values())]}
    values = {name: data_url(path.read_bytes(), mime) for name, (path, mime) in assets.items()}
    # Arabic words remove the directional ambiguity of a dash between day numbers.
    date_label = issue['date_label'].removesuffix(' ' + str(issue['week']['year'])).replace(' – ', ' إلى ')
    values.update(date=text(date_label), week=text(str(issue['week']['number'])), year=text(str(issue['week']['year'])),
                  opening=paragraphs(issue['opening']['paragraphs']), disclaimer=text(issue['disclaimer']['text']))
    values['highlights'] = ''.join(
        f'<section class="brief" data-slot="F-brief-{i}" data-source-url="{escape(h["links"][0]["url"], quote=True)}"><h3>{text(h["title"])}</h3>'
        + paragraphs(h['paragraphs']) + f'<small class="source">{text(source_credit(h, issue))}</small></section>'
        for i, h in enumerate(issue['opening']['highlights'], 1))
    surveillance, *sections = issue['supporting_sections']
    rows = surveillance['blocks'][0]['rows']
    values['surveillance'] = '<section class="surveillance" data-slot="F-surveillance"><h3>' + text(surveillance['title']) + '</h3><table><thead>'
    for i, row in enumerate(rows):
        tag = 'th' if i == 0 else 'td'
        values['surveillance'] += '<tr>' + ''.join(f'<{tag}>{text(c["text"])}</{tag}>' for c in row) + '</tr>'
        if i == 0:
            values['surveillance'] += '</thead><tbody>'
    values['surveillance'] += '</tbody></table></section>'
    values['knowledge'] = ''
    for i, section in enumerate(sections, 1):
        kind = {'رقم يهمك': ' number', 'دراسة على الماشي': ' study', 'نصيحة موسمية': ' seasonal', 'في مثل هذا الأسبوع': ' history'}.get(section['title'], '')
        source = section.get('source_url', '')
        credit = '<small class="source">' + text('المصدر: ' + section['source_credit']) + '</small>' if source else ''
        values['knowledge'] += (f'<section class="knowledge-item{kind}" data-slot="B-section-{i}" data-source-url="{escape(source, quote=True)}"><h3>{text(section["title"])}</h3>'
                                + paragraphs(section['paragraphs']) + credit + '</section>')
    assert set(issue['print_layout'].values()) <= set(issue['selection']['selected_ids'])
    for slot, identity in issue['print_layout'].items():
        article = next(a for a in issue['selected_articles'] if a['id'] == identity)
        image = article['image']
        path = ROOT / 'deployment/print-weekly' / image['path']
        raw = path.read_bytes()
        hashes[str(path.relative_to(ROOT))] = hashlib.sha256(raw).hexdigest()
        assert hashes[str(path.relative_to(ROOT))] == image['sha256'], identity + ': image changed'
        with Image.open(path) as saved:
            assert saved.size == (image['width'], image['height'])
        caption = image['caption']
        caption_html = f'<figcaption>{text(caption)}</figcaption>' if caption and caption != OMITTED_PRINT_CAPTION else ''
        values[slot] = f'<h2 data-article-id="{identity}" data-source-url="{escape(article["source_url"], quote=True)}">{text(article["title"])}</h2><figure>' + (
            f'<img class="photo" src="{data_url(raw, "image/png")}" width="{image["width"]}" height="{image["height"]}" alt="{escape(image["alt"], quote=True)}">'
            + caption_html + '</figure><div class="copy">'
            + paragraphs(article['body_paragraphs']) + '<p class="source">'
            + text(article_credit(article)) + '</p></div>')
    for name, value in values.items():
        assert '{{' + name + '}}' in markup, 'Template not ready: missing placeholder ' + name
        markup = markup.replace('{{' + name + '}}', value)
    assert '{{' not in markup, 'Unresolved placeholder'
    return markup, hashes


async def assets_ready(page):
    await page.evaluate("""async () => {
      await document.fonts.ready;
      await document.fonts.load('600 16px "Print Text"', 'الصحة WHO');
      await document.fonts.load('700 16px "Print Digits"', '2026');
      for (const image of document.images) {
        await image.decode();
        if (!image.naturalWidth || !image.naturalHeight) throw Error('Image failed: ' + image.alt);
      }
      for (const family of ['Print Text', 'Print Digits']) {
        if (![...document.fonts].some(f => f.family === family && f.status === 'loaded'))
          throw Error('Font failed: ' + family);
      }
    }""")


async def expect_asset_failure(page, markup, name):
    await page.set_content(markup)
    try:
        await assets_ready(page)
    except Exception:
        return name
    raise AssertionError(name + ' was not rejected')


def normalized(value):
    return ' '.join(unicodedata.normalize('NFC', re.sub('[\u2066-\u2069\u200e\u200f]', '', value)).split())


async def content_errors(page, captured=None):
    issue, errors = print_issue(issue_data() if captured is None else captured), []

    async def matches(selector, values):
        actual = await page.locator(selector).all_text_contents()
        expected = [editorial.standardize_text(v, DICTIONARIES) for v in values]
        if list(map(normalized, actual)) != list(map(normalized, expected)):
            errors.append('content incomplete: ' + selector)

    await matches('.opening p', issue['opening']['paragraphs'])
    await matches('.brief h3', [h['title'] for h in issue['opening']['highlights']])
    await matches('.brief p', [p for h in issue['opening']['highlights'] for p in h['paragraphs']])
    await matches('.brief .source', [source_credit(h, issue) for h in issue['opening']['highlights']])
    await matches('.surveillance h3', [issue['supporting_sections'][0]['title']])
    await matches('.surveillance th, .surveillance td', [c['text'] for r in issue['supporting_sections'][0]['blocks'][0]['rows'] for c in r])
    for i, section in enumerate(issue['supporting_sections'][1:], 1):
        await matches(f'[data-slot="B-section-{i}"] h3', [section['title']])
        await matches(f'[data-slot="B-section-{i}"] p', section['paragraphs'])
    study = issue['supporting_sections'][2]
    await matches('.study .source', ['المصدر: ' + study['source_credit']] if study['source_url'] else [])
    if await page.locator('.study').count() != 1:
        errors.append('exactly one study section required')
    else:
        actual_url = await page.locator('.study').get_attribute('data-source-url')
        if actual_url != study['source_url']:
            errors.append('study source provenance mismatch')
    news_urls = await page.locator('.brief[data-source-url], [data-article-id]').evaluate_all('els=>els.map(e=>e.dataset.sourceUrl)')
    if study['source_url'] and source_identity(study['source_url']) in map(source_identity, news_urls):
        errors.append('study duplicated in articles/highlights')
    for slot, identity in issue['print_layout'].items():
        selector = '.' + slot.replace('_', '-')
        article = next(a for a in issue['selected_articles'] if a['id'] == identity)
        await matches(selector + ' h2', [article['title']])
        await matches(selector + ' .copy p:not(.source)', article['body_paragraphs'])
        caption = article['image']['caption']
        await matches(selector + ' figcaption', [caption] if caption and caption != OMITTED_PRINT_CAPTION else [])
        if await page.locator(selector + ' img').get_attribute('alt') != article['image']['alt']:
            errors.append('saved image alt text changed')
        await matches(selector + ' .copy .source', [article_credit(article)])
    await matches('.back-support .copy .source', ['المصدر: BBC News'])
    await matches('.lead .copy .source', ['المصدر: The Guardian'])
    await matches('.masthead p', ['41', '2026', '11 إلى 17 أكتوبر'])
    await matches('.brand-name', ['رادار صحة'])
    if await page.locator('.logo').get_attribute('src') != data_url(LOGO.read_bytes(), 'image/png'):
        errors.append('Logov2 bytes mismatch')
    await matches('.week-number', ['41'])
    await matches('.week-year', ['2026'])
    await matches('.summary-title', ['ملخص الاسبوع'])
    await matches('.surveillance h3', ['رصد الاسبوع'])
    for credit in await page.locator('.source').all_text_contents():
        if not credit.startswith('المصدر: ') or credit.count('المصدر') != 1:
            errors.append('every source credit requires exactly one المصدر label')
    for paragraph in await page.locator('.knowledge-item:not(.study) p').all_text_contents():
        if paragraph.count('المصدر') > 1:
            errors.append('duplicate inline source label')
    await matches('.date-range, .back-head p', ['11 إلى 17 أكتوبر', '11 إلى 17 أكتوبر'])
    if await page.locator('.issue-strip').count():
        errors.append('duplicate issue strip forbidden')
    await matches('.knowledge > .section-title', ['معرفة'])
    await matches('.page-number', ['1', '2'])
    await matches('.disclaimer', [DISCLAIMER])
    if await page.locator('article').count() != 3:
        errors.append('exactly three selected articles required')
    ids = await page.locator('[data-article-id]').evaluate_all('els => els.map(e=>e.dataset.articleId)')
    if ids != list(issue['print_layout'].values()):
        errors.append('incorrect final layout IDs')
    sheets = ' '.join(await page.locator('.sheet').all_text_contents())
    if OMITTED_PRINT_CAPTION in sheets:
        errors.append('requested image label must not appear in printed text')
    if normalized(issue['disclaimer']['text']) not in normalized(sheets):
        errors.append('missing disclaimer')
    return errors


async def validation_errors(page, captured=None):
    return await page.evaluate(GEOMETRY) + await page.evaluate(PRINT_GEOMETRY) + await content_errors(page, captured)


def resolution(image):
    image['dpi'] = round(min(image['width'] / (image['placedWidthMM']/25.4),
                             image['height'] / (image['placedHeightMM']/25.4)), 1)
    image['resolution'] = 'replace before press (<150 dpi)' if image['dpi'] < 150 else '>=150 dpi'
    return image


async def study_checks(page):
    captured = issue_data()
    before = deepcopy(captured)
    derived = print_issue(captured)
    assert captured == before, 'Print selection mutated captured evidence'
    assert derived['print_layout'] == LAYOUT
    assert 'article-04' not in derived['print_layout'].values()
    study = derived['supporting_sections'][2]
    assert study['source_credit'] == 'BBC News' and study['source_url']
    assert study['paragraphs'] == captured['supporting_sections'][2]['paragraphs']
    results = []
    for case in ('no source', 'unknown source', 'no study text', 'no saved source body'):
        fixture = deepcopy(captured)
        section = fixture['supporting_sections'][2]
        if case == 'no source':
            section['blocks'] = []
        elif case == 'unknown source':
            section['blocks'][0]['links'][0]['url'] = 'https://example.invalid/unavailable-study'
        elif case == 'no study text':
            section['paragraphs'] = []
        else:
            next(a for a in fixture['article_inventory'] if a['id'] == 'article-04')['body_paragraphs'] = []
        markup, _ = compose(captured=fixture)
        await page.set_content(markup)
        await assets_ready(page)
        assert not await validation_errors(page, fixture), case
        assert await page.locator('.study h3').text_content() == 'دراسة على الماشي'
        assert await page.locator('.study p, .study small').count() == 0, case
        assert await page.locator('.study').get_attribute('data-source-url') == '', case
        await page.locator('.study').evaluate("e=>e.insertAdjacentHTML('beforeend','<p>نص بديل غير مسند</p>')")
        assert await content_errors(page, fixture), 'Invented empty-study fallback not detected'
        results.append(case + ': empty body, invented fallback rejected')
    # An already-highlighted study is removed by source identity, including tracking variants.
    fixture = deepcopy(captured)
    fixture['opening']['highlights'][0] = {
        'title': 'دراسة مكررة', 'paragraphs': study['paragraphs'],
        'links': [{'url': source_identity(study['source_url']) + '?utm_source=print-test'}]}
    clean = print_issue(fixture)
    assert len(clean['opening']['highlights']) == 5
    assert all(source_identity(link['url']) != source_identity(study['source_url'])
               for h in clean['opening']['highlights'] for link in h['links'])
    assert clean['opening']['highlights'][-1]['title'] in [a['title'] for a in captured['article_inventory']]
    markup, _ = compose(captured=fixture)
    await page.set_content(markup)
    await assets_ready(page)
    assert not await content_errors(page, fixture)
    results.append('highlighted study excluded; saved alternative selected')
    return results


async def caption_checks(page):
    fixture = issue_data()
    before = deepcopy(fixture)
    article = next(a for a in fixture['selected_articles'] if a['id'] == LAYOUT['lead'])
    article['image']['caption'] = 'صورة من المصدر'
    markup, _ = compose(captured=fixture)
    await page.set_content(markup)
    await assets_ready(page)
    assert not await validation_errors(page, fixture)
    assert await page.locator('.lead figcaption').text_content() == 'صورة من المصدر'
    assert await page.locator('.lead img').get_attribute('alt') == article['image']['alt']
    await page.locator('.lead figcaption').evaluate('e=>e.remove()')
    assert await content_errors(page, fixture), 'Unrelated caption removal not detected'
    assert issue_data() == before, 'Saved caption/provenance changed'
    return ['other caption retained; removal rejected', 'saved alt text and capture unchanged']


async def self_check():
    """Exercise the actual composition and source-selection edge cases offline."""
    markup, _ = compose()
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path='/opt/google/chrome/chrome', args=['--no-sandbox'], headless=True)
        page = await browser.new_page()
        await page.emulate_media(media='print')
        await page.route('**/*', lambda route: route.abort())
        await page.set_content(markup)
        await assets_ready(page)
        assert not await content_errors(page)
        await study_checks(page)
        await caption_checks(page)
        for selector in ('.brief p', '.knowledge-item', '.surveillance', '.lead .copy p'):
            await page.set_content(markup)
            await page.locator(selector).first.evaluate('e=>e.remove()')
            assert await content_errors(page), selector
        value = '<unsafe> WHO A&E 1,222 2026-10-17 نص'
        await page.set_content('<p>' + text(value) + '</p>')
        assert await page.locator('p').text_content() == editorial.standardize_text(value, DICTIONARIES)
        assert not await page.locator('unsafe').count()
        assert await page.locator('bdi[dir=ltr]').count()
        for prefix, label in [('src="data:image/png;base64,', 'image'),
                              ('data:font/ttf;base64,', 'Arsenica'),
                              ('data:font/woff2;base64,', 'Thmanyah')]:
            await expect_asset_failure(page, markup.replace(prefix, prefix + 'BROKEN', 1), label)
        # Tiny independent geometry proof; no replacement CSS is applied to the real template.
        fixture = '''<style>*{box-sizing:border-box}body{margin:0}.sheet{width:279mm;height:432mm;padding:14mm}
          .sixcol{display:grid;grid-template-columns:repeat(6,1fr);gap:4mm}
          .brief,.surveillance,.knowledge-item{grid-column:span 2}p{margin:0}</style>
          <section class="sheet"><div class="headlines sixcol">'''
        fixture += ''.join(f'<section class="brief" data-slot="brief-{i}"><p>test {i}</p></section>' for i in range(5))
        fixture += '<section class="surveillance" data-slot="F-surveillance"><p>table</p></section></div></section><section class="sheet"><div class="knowledge sixcol">'
        fixture += ''.join(f'<section class="knowledge-item" data-slot="section-{i}"><p>support {i}</p></section>' for i in range(5))
        fixture += '</div></section>'
        await page.set_content(fixture)
        assert not await page.evaluate(GEOMETRY)
        await page.locator('.sheet').first.evaluate("e=>e.style.width='200mm'")
        assert 'incorrect paper dimensions' in await page.evaluate(GEOMETRY)
        for code, expected in [
            ("e.style.marginLeft='3mm'", 'misaligned child'),
            ("e.style.overflow='hidden';e.style.height='1px'", 'clipping/shrinking'),
            ("const a=e.getBoundingClientRect(),b=e.nextElementSibling.getBoundingClientRect();e.style.position='relative';e.style.left=(b.left-a.left)+'px'", 'overlapping modules'),
        ]:
            await page.set_content(fixture)
            await page.locator('.brief').first.evaluate('e=>{' + code + '}')
            assert any(expected in error for error in await page.evaluate(GEOMETRY)), expected
        low = resolution({'width': 20, 'height': 10, 'placedWidthMM': 100, 'placedHeightMM': 50})
        assert low['dpi'] < 150 and low['resolution'].startswith('replace')
        await browser.close()
    print('Offline renderer self-check passed: assets + image/font failures, escaped bidi text, all source paragraphs/table cells, missing-content mutations, geometry positive + overlap/alignment/clipping negatives, synthetic low DPI.')


async def diagnose():
    """Measure the unchanged print composition even when validation fails."""
    markup, hashes = compose()
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path='/opt/google/chrome/chrome',
            args=['--no-sandbox', '--disable-dev-shm-usage'], headless=True)
        page = await browser.new_page(viewport={'width': 1100, 'height': 1700}, device_scale_factor=1)
        await page.emulate_media(media='print')
        await page.route('**/*', lambda route: route.abort())
        await page.set_content(markup)
        await assets_ready(page)
        report = await page.evaluate(r"""() => {
          const mm=25.4/96, n=x=>Number.isFinite(x)?Math.round(x*mm*100)/100:null;
          const label=e=>e.tagName.toLowerCase()+(e.className?'.'+String(e.className).trim().replaceAll(' ','.'):'');
          const rect=(r,origin)=>({left:n(r.left-origin.left),top:n(r.top-origin.top),
            right:n(r.right-origin.left),bottom:n(r.bottom-origin.top),width:n(r.width),height:n(r.height)});
          function ranges(el) {
            const walker=document.createTreeWalker(el,NodeFilter.SHOW_TEXT), result=[];
            while(walker.nextNode()) {
              if(!walker.currentNode.textContent.trim()) continue;
              const r=document.createRange();r.selectNodeContents(walker.currentNode);
              result.push(...r.getClientRects());
            }
            return result;
          }
          function measure(el,origin) {
            const b=el.getBoundingClientRect(),s=getComputedStyle(el),rs=ranges(el);
            const bottom=Math.max(b.top,...rs.map(r=>r.bottom));
            const lines=[...new Set(rs.map(r=>Math.round(r.top*10)/10))].sort((a,b)=>a-b);
            return {element:label(el),text:el.textContent.trim(),box_mm:rect(b,origin),
              text_bottom_mm:n(bottom-origin.top),text_overflow_bottom_mm:n(Math.max(0,bottom-b.bottom)),
              text_top_mm:rs.length?n(Math.min(...rs.map(r=>r.top))-origin.top):null,
              line_tops_mm:lines.map(y=>n(y-origin.top)),range_heights_mm:[...new Set(rs.map(r=>n(r.height)))],
              font_pt:Math.round(parseFloat(s.fontSize)*.75*100)/100,line_height_mm:n(parseFloat(s.lineHeight)),
              font_family:s.fontFamily,font_weight:s.fontWeight,column_count:s.columnCount,
              margin_top_mm:n(parseFloat(s.marginTop)),margin_bottom_mm:n(parseFloat(s.marginBottom)),
              padding_top_mm:n(parseFloat(s.paddingTop)),padding_bottom_mm:n(parseFloat(s.paddingBottom)),
              float:s.cssFloat};
          }
          const sheets=[...document.querySelectorAll('.sheet')].map(sheet=>{
            const b=sheet.getBoundingClientRect(),s=getComputedStyle(sheet);
            const slots=[...sheet.querySelectorAll('[data-slot]')].map(slot=>{
              const r=slot.getBoundingClientRect();
              // Stretched grid wrappers are allocations, not occupied copy/image height.
              const els=[...slot.querySelectorAll('h1,h2,h3,p,img,figcaption,table,th,td,small.source')];
              const rs=ranges(slot),all=[...els.map(e=>e.getBoundingClientRect()),...rs];
              const bottom=Math.max(r.top,...all.map(x=>x.bottom)),top=Math.min(r.top,...all.map(x=>x.top));
              return {slot:slot.dataset.slot,box_mm:rect(r,b),
                content_bottom_mm:n(bottom-b.top),needed_height_mm:n(bottom-r.top),
                overflow_bottom_mm:n(Math.max(0,bottom-r.bottom)),unused_bottom_mm:n(Math.max(0,r.bottom-bottom)),
                overflow_top_mm:n(r.top-top),
                overflow_left_mm:n(Math.max(0,r.left-Math.min(r.left,...all.map(x=>x.left)))),
                overflow_right_mm:n(Math.max(0,Math.max(r.right,...all.map(x=>x.right))-r.right)),
                children:[...slot.children].map(e=>measure(e,b)),
                leaves:[...slot.querySelectorAll('h1,h2,h3,p,figcaption,small.source,th,td')].map(e=>measure(e,b))};
            });
            const grids=[sheet,...sheet.querySelectorAll('.sixcol,.lead')].map(grid=>{
              const r=grid.getBoundingClientRect(),s=getComputedStyle(grid);
              return {element:label(grid),box_mm:rect(r,b),rows_mm:s.gridTemplateRows.split(' ').map(x=>n(parseFloat(x))),
                columns_mm:s.gridTemplateColumns.split(' ').map(x=>n(parseFloat(x))),row_gap_mm:n(parseFloat(s.rowGap)),
                children:[...grid.children].map(e=>({element:label(e),slot:e.dataset.slot||null,box_mm:rect(e.getBoundingClientRect(),b)}))};
            });
            return {side:sheet.classList.contains('front')?'front':'back',height_mm:n(b.height),
              safe_bottom_mm:n(b.height)-14,slots,grids};
          });
          const images=[...document.querySelectorAll('.sheet img')].map(i=>{
            const b=i.getBoundingClientRect(),s=getComputedStyle(i),parent=getComputedStyle(i.parentElement);
            return {element:label(i),alt:i.alt,intrinsic_px:[i.naturalWidth,i.naturalHeight],
              placed_mm:[n(b.width),n(b.height)],fit:s.objectFit,background:parent.backgroundColor};
          });
          const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d');
          const font_metrics=[...document.querySelectorAll('.opening p,.lead .copy p,.brief p,.brief h3,.surveillance h3')].map(e=>{
            const s=getComputedStyle(e);ctx.font=`${s.fontWeight} ${s.fontSize} ${s.fontFamily}`;
            const m=ctx.measureText('الصحة العامة WHO 2026');
            return {element:label(e),font_pt:parseFloat(s.fontSize)*.75,line_height_mm:n(parseFloat(s.lineHeight)),
              font_ascent_mm:n(m.fontBoundingBoxAscent),font_descent_mm:n(m.fontBoundingBoxDescent),
              actual_ascent_mm:n(m.actualBoundingBoxAscent),actual_descent_mm:n(m.actualBoundingBoxDescent)};
          });
          return {sheets,images,font_metrics};
        }""")
        report['validation_errors'] = await validation_errors(page)
        cdp = await page.context.new_cdp_session(page)
        await cdp.send('DOM.enable')
        await cdp.send('CSS.enable')
        document = await cdp.send('DOM.getDocument')
        nodes = await cdp.send('DOM.querySelectorAll', {'nodeId': document['root']['nodeId'],
            'selector': '.sheet h2,.sheet h3,.sheet p,.sheet td,.sheet small'})
        used_fonts = {}
        for node in nodes['nodeIds']:
            for font in (await cdp.send('CSS.getPlatformFontsForNode', {'nodeId': node}))['fonts']:
                used_fonts[font['familyName']] = font['isCustomFont']
        report['used_fonts_custom'] = used_fonts
        report['source_sha256'] = hashes
        report['final_layout_ids'] = LAYOUT
        report['logov2_bytes_verified'] = await page.locator('.logo').get_attribute('src') == data_url(LOGO.read_bytes(), 'image/png')
        for side in ('front', 'back'):
            await page.locator('.sheet.' + side).screenshot(path=str(OUT / f'diagnostic-{side}.png'))
        await page.pdf(path=str(OUT / 'diagnostic.pdf'), prefer_css_page_size=True,
            print_background=True, display_header_footer=False, scale=1)
        await browser.close()
    (OUT / 'diagnostic.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    summary = {'validation_errors': report['validation_errors'], 'images': report['images'],
        'logov2_bytes_verified': report['logov2_bytes_verified'],
        'used_fonts_custom': report['used_fonts_custom'], 'sheets': []}
    for sheet in report['sheets']:
        summary['sheets'].append({'side': sheet['side'], 'safe_bottom_mm': sheet['safe_bottom_mm'],
            'grids': [{k: v for k, v in g.items() if k != 'children'} for g in sheet['grids']],
            'slots': [{k: v for k, v in slot.items() if k not in ('children', 'leaves')} for slot in sheet['slots']]})
    (OUT / 'diagnostic-summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    print('Logov2 bytes verified:', report['logov2_bytes_verified'], '| Custom fonts:', used_fonts)
    for sheet in report['sheets']:
        print(sheet['side'], '| grid rows mm:', sheet['grids'][0]['rows_mm'])
        for slot in sheet['slots']:
            print(slot['slot'], '| allocated/needed/bottom overflow/top overflow/unused mm:',
                slot['box_mm']['height'], slot['needed_height_mm'], slot['overflow_bottom_mm'],
                slot['overflow_top_mm'], slot['unused_bottom_mm'])
    print('Validation errors:', json.dumps(report['validation_errors'], ensure_ascii=False))


async def run():
    markup, hashes = compose()
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path='/opt/google/chrome/chrome',
            args=['--no-sandbox', '--disable-dev-shm-usage'], headless=True)
        page = await browser.new_page(viewport={'width': 1100, 'height': 1700}, device_scale_factor=1)
        await page.emulate_media(media='print')
        await page.route('**/*', lambda route: route.abort())
        await page.set_content(markup)
        await assets_ready(page)
        errors = await validation_errors(page)
        if errors:
            (OUT / 'fit-failures.json').write_text(json.dumps({'errors': errors, 'layout': LAYOUT}, ensure_ascii=False, indent=2))
        assert not errors, errors
        slots = await page.locator('[data-slot]').evaluate_all("""els => els.map(e => ({
          name:e.dataset.slot, widthMM:e.getBoundingClientRect().width*25.4/96,
          heightMM:e.getBoundingClientRect().height*25.4/96
        }))""")
        print_geometry = await page.locator('.sheet').evaluate_all('els=>els.map(e=>[e.getBoundingClientRect().width,e.getBoundingClientRect().height])')
        await page.locator('body').evaluate("e=>e.classList.add('review-guides')")
        assert not await page.evaluate(GEOMETRY), 'Review guides must not change print geometry'
        for sheet in await page.locator('.sheet').all():
            for pseudo in ('::before', '::after'):
                assert await sheet.evaluate('(e,p)=>{const s=getComputedStyle(e,p);return s.display==="none" || ["none","normal"].includes(s.content)}', pseudo), 'Print review guides visible'
        await page.locator('body').evaluate("e=>e.classList.remove('review-guides')")
        assert await page.locator('.copy p:not(.source)').evaluate_all('els=>els.every(e=>Math.abs(parseFloat(getComputedStyle(e).fontSize)-13*96/72)<.1)'), 'Body copy must be 13pt'
        assert 'مراكز مكافحة الأمراض والوقاية منها' in await page.locator('.lead h2').text_content()
        assert '1,715' in await page.locator('.surveillance').text_content()
        assert '8,034' in await page.locator('.surveillance').text_content()
        separators = await page.locator('.headlines,.knowledge').evaluate_all('els=>els.map(e=>(e.getBoundingClientRect().top-e.closest(".sheet").getBoundingClientRect().top)*25.4/96)')

        # Validate that the actual shaping engine used embedded custom fonts, not fallbacks.
        cdp = await page.context.new_cdp_session(page)
        await cdp.send('DOM.enable')
        await cdp.send('CSS.enable')
        document = await cdp.send('DOM.getDocument', {'depth': -1})
        nodes = await cdp.send('DOM.querySelectorAll', {'nodeId': document['root']['nodeId'],
            'selector': '.sheet h1, .sheet h2, .sheet h3, .sheet p, .sheet bdi, .sheet figcaption, .sheet th, .sheet td, .sheet small'})
        fonts = []
        for node in nodes['nodeIds']:
            fonts.extend((await cdp.send('CSS.getPlatformFontsForNode', {'nodeId': node}))['fonts'])
        assert fonts and all(f['isCustomFont'] for f in fonts), ('Unexpected fallback font', fonts)
        assert any('Arsenica' in f['familyName'] for f in fonts), fonts
        assert any('thmanyah' in f['familyName'].lower() for f in fonts), fonts

        images = await page.locator('.sheet img').evaluate_all("""images => images.map(i => ({
          name:i.alt, width:i.naturalWidth, height:i.naturalHeight,
          placedWidthMM:i.getBoundingClientRect().width*25.4/96,
          placedHeightMM:i.getBoundingClientRect().height*25.4/96,
          fit:getComputedStyle(i).objectFit,
          photo:i.classList.contains('photo'),
          parentWidth:i.parentElement.getBoundingClientRect().width,
          placedWidth:i.getBoundingClientRect().width,
          placedHeight:i.getBoundingClientRect().height
        }))""")
        for image in images:
            if image['photo']:
                assert image['fit'] == 'contain', image
                assert abs(image['placedWidth']/image['placedHeight'] - image['width']/image['height']) < .005, ('Image stretched/cropped', image)
                assert abs(image['placedWidth']-image['parentWidth']) < 1, ('Photo not full figure width', image)
            resolution(image)
        await page.pdf(path=str(OUT / 'prototype.pdf'), prefer_css_page_size=True,
                       print_background=True, display_header_footer=False, scale=1)
        (OUT / 'prototype.html').write_text(markup)

        # Failure cases reuse the actual composition/validator; never write over the good PDF.
        negative = []
        await page.locator('.opening p').first.evaluate("e => e.textContent = 'أخبار الصحة العامة لهذا الأسبوع.'")
        assert not await page.evaluate(GEOMETRY), 'Short opening must fit without reflowing slots'
        for selector, label in [('.opening p', 'overfull opening'), ('.lead h2', 'long Arabic headline'),
                                ('.back-main .copy p', 'overfull article')]:
            await page.set_content(markup)
            await assets_ready(page)
            await page.locator(selector).first.evaluate("e => e.textContent = 'الصحة العامة WHO 2026 نص طويل يحتاج اختصارًا تحريريًا. '.repeat(100)")
            assert await page.evaluate(GEOMETRY), label + ' not detected'
            negative.append(label)
        for selector, code, label, expected in [
            ('.logo', "e.style.height='99mm'", 'square mark overflow', 'bounded square Logov2'),
            ('.masthead', "e.style.height='50mm'", 'masthead height changed', '44mm masthead'),
            ('.brand-name', 'e.remove()', 'missing app name', 'content incomplete'),
            ('.brief', "const a=e.getBoundingClientRect(),b=e.nextElementSibling.getBoundingClientRect();e.style.position='relative';e.style.left=(b.left-a.left)+'px';e.style.top=(b.top-a.top)+'px'", 'overlapping module', 'overlapping modules'),
            ('.brief', "e.style.marginInlineStart='3mm'", 'misaligned grid child', 'misaligned child'),
            ('.lead .copy', "e.style.height='5mm';e.style.overflow='hidden'", 'clipped copy', 'clipping/shrinking'),
            ('.knowledge-item', 'e.remove()', 'missing supporting section', 'content incomplete'),
            ('.brief p', 'e.remove()', 'missing highlight paragraph', 'content incomplete'),
            ('.lead .copy p', 'e.remove()', 'missing article paragraph', 'content incomplete'),
            ('.surveillance', 'e.remove()', 'missing surveillance', 'content incomplete'),
            ('.back-main .copy p', "const a=e.getBoundingClientRect(),b=e.nextElementSibling.getBoundingClientRect();e.style.position='relative';e.style.left=(b.left-a.left)+'px';e.style.top=(b.top-a.top)+'px'", 'overlapping leaf copy', 'overlapping leaf'),
            ('.week-banner', "e.style.position='relative';e.style.left='5mm'", 'off-center week', 'week banner not centered'),
            ('.week-banner', "e.style.display='flex'", 'unstacked week/year', 'week/year must stack centered'),
            ('.week-number', "e.style.fontSize='16pt'", 'small week number', 'large standalone week required'),
            ('.week-year', "e.style.textAlign='right'", 'uncentered year', 'week/year must stack centered'),
            ('.week-year', "e.textContent='لعام 2026'", 'non-standalone year', 'content incomplete'),
            ('.opening', "e.style.borderBottom='none'", 'missing summary rule', 'summary and separator'),
            ('.summary-title', "e.style.textAlign='right'", 'uncentered summary', 'summary and separator'),
            ('.summary-title', "e.textContent='ملخص الأسبوع'", 'incorrect summary wording', 'content incomplete'),
            ('.lead .source', "e.textContent='The Guardian'", 'unlabelled article source', 'exactly one المصدر'),
            ('.brief .source', "e.textContent='The Guardian'", 'unlabelled highlight source', 'exactly one المصدر'),
            ('.study .source', "e.textContent='BBC News'", 'unlabelled study source', 'exactly one المصدر'),
            ('.seasonal p', "e.textContent=e.textContent.replace('المصدر:', 'المصدر: المصدر:')", 'duplicated inline advice label', 'duplicate inline source'),
            ('.lead figure', f"e.insertAdjacentHTML('beforeend','<figcaption>{OMITTED_PRINT_CAPTION}</figcaption>')", 'removed image label reintroduced', 'must not appear in printed text'),
            ('.lead img', "e.alt='صورة'", 'changed saved image alt', 'saved image alt text changed'),
            ('.knowledge', "e.style.position='relative';e.style.top='3mm'", 'unequal main rules', 'separators must share'),
            ('.lead .copy p', "e.style.textAlign='right'", 'unjustified body', 'body justification'),
            ('.brief p', "e.style.textAlignLast='justify'", 'stretched final line', 'natural last line'),
            ('.page-number', 'e.remove()', 'missing page number', 'content incomplete'),
            ('.date-range', "e.textContent += ' 2026'", 'duplicate date year', 'content incomplete'),
            ('.masthead', "e.insertAdjacentHTML('beforeend','<p>الأسبوع الوبائي 41</p>')", 'duplicate masthead date', 'content incomplete'),
            ('.masthead', "e.insertAdjacentHTML('afterend','<div class=issue-strip>الأسبوع الوبائي 41</div>')", 'duplicate issue strip', 'duplicate issue strip forbidden'),
            ('.surveillance h3', "e.textContent='رصد الأوبئة'", 'old surveillance label', 'content incomplete'),
            ('.knowledge > h2', 'e.remove()', 'missing knowledge title', 'content incomplete'),
            ('.number h3', "e.textContent='رقم الأسبوع'", 'old number label', 'content incomplete'),
            ('.disclaimer', "e.textContent='هذه النشرة للتوعية العامة'", 'wrong disclaimer', 'content incomplete'),
            ('.study p', 'e.remove()', 'missing sourced study body', 'content incomplete'),
            ('.study .source', 'e.remove()', 'missing study credit', 'content incomplete'),
            ('.study', "e.dataset.sourceUrl=''", 'missing study provenance', 'study source provenance'),
            ('.brief', "e.dataset.sourceUrl=document.querySelector('.study').dataset.sourceUrl", 'duplicate study highlight', 'study duplicated'),
            ('.back-support h2', "e.dataset.sourceUrl=document.querySelector('.study').dataset.sourceUrl", 'duplicate study article', 'study duplicated'),
        ]:
            await page.set_content(markup)
            await assets_ready(page)
            await page.locator(selector).first.evaluate('e=>{' + code + '}')
            assert any(expected in error for error in await validation_errors(page)), label + ' not detected'
            negative.append(label)
        negative.append(await expect_asset_failure(page, markup.replace('src="data:image/png;base64,', 'src="data:image/png;base64,BROKEN', 1), 'missing image'))
        negative.append(await expect_asset_failure(page, markup.replace('data:font/ttf;base64,', 'data:font/ttf;base64,BROKEN'), 'broken Arsenica'))
        negative.append(await expect_asset_failure(page, markup.replace('data:font/woff2;base64,', 'data:font/woff2;base64,BROKEN'), 'broken Thmanyah'))
        synthetic = resolution(dict(images[-1], width=20, height=10))
        assert synthetic['dpi'] < 150 and synthetic['resolution'].startswith('replace'), synthetic
        negative.append('synthetic low-resolution image flagged')
        study_results = await study_checks(page)
        caption_results = await caption_checks(page)
        await page.set_content(markup)
        await assets_ready(page)
        await page.emulate_media(media='screen')
        screen_checks = []
        for width in (1440, 390):
            await page.set_viewport_size({'width': width, 'height': 1000})
            preview = await page.locator('.preview').evaluate('(e)=>({zoom:parseFloat(getComputedStyle(e).zoom),transform:getComputedStyle(e).transform})')
            assert 0 < preview['zoom'] <= 1 and preview['transform'] == 'none', preview
            assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), f'{width}px screen overflow'
            for guides in (False, True):
                await page.locator('body').evaluate('(e,on)=>e.classList.toggle("review-guides",on)', guides)
                assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), 'Review screen overflow'
            screen_checks.append({'width': width, **preview})
        await page.emulate_media(media='print')
        assert await page.locator('.preview').evaluate('e=>getComputedStyle(e).zoom') == '1', 'Screen zoom leaked into print'
        assert await page.locator('.sheet').evaluate_all('els=>els.map(e=>[e.getBoundingClientRect().width,e.getBoundingClientRect().height])') == print_geometry
        assert not await validation_errors(page), 'Screen viewport/guides changed print layout'
        chrome = browser.version
        await browser.close()

    pdf = fitz.open(OUT / 'prototype.pdf')
    assert len(pdf) == 2, ('Page count', len(pdf))
    embedded = set()
    for index, side in enumerate(('front', 'back')):
        page = pdf[index]
        assert abs(page.rect.width * 25.4/72 - 279) < .2
        assert abs(page.rect.height * 25.4/72 - 432) < .2
        assert not page.get_links(), 'PDF link annotations forbidden'
        assert not list(page.annots() or []), 'Unexpected annotation'
        assert not list(page.widgets() or []), 'Unexpected form widget'
        assert len(page.get_text().strip()) > 200, 'Missing selectable/sharp text'
        for word in page.get_text('words'):
            assert word[0] >= 13.5*72/25.4 and word[1] >= 13.5*72/25.4
            assert word[2] <= (279-13.5)*72/25.4 and word[3] <= (432-13.5)*72/25.4, 'PDF text outside safe area'
        for font in page.get_fonts(full=True):
            name, ext, kind, data = pdf.extract_font(font[0])
            if kind == 'Type3':
                # Chrome embeds this existing WOFF2 as vector CharProcs, not FontFile.
                descriptor = int(pdf.xref_get_key(font[0], 'FontDescriptor')[1].split()[0])
                name = pdf.xref_get_key(descriptor, 'FontName')[1]
                procs = pdf.xref_get_key(font[0], 'CharProcs')[1]
                refs = re.findall(r'(\d+) 0 R', procs)
                assert refs and pdf.xref_get_key(font[0], 'ToUnicode')[0] == 'xref'
                for ref in refs:
                    glyph = pdf.xref_stream(int(ref))
                    assert glyph and b'd1' in glyph and b'Do' not in glyph, 'Non-vector/unembedded glyph'
            else:
                assert data, ('Font not embedded', name)
            embedded.add(name)
        page.get_pixmap(dpi=120, alpha=False).save(OUT / (side + '.png'))
    assert any('Arsenica' in f for f in embedded), embedded
    assert any('thmanyah' in f.lower() for f in embedded), embedded
    with Image.open(OUT / 'front.png') as front, Image.open(OUT / 'back.png') as back:
        pair = Image.new('RGB', (front.width + back.width, max(front.height, back.height)), 'white')
        pair.paste(front, (0, 0)); pair.paste(back, (front.width, 0))
        pair.save(OUT / 'pair.png')
    report = {'status': 'prototype checks passed; editorial/physical approval pending',
        'arrangement': 'front lead; back main + support; five highlights + surveillance; five knowledge sections',
        'final_layout_ids': LAYOUT, 'sampled_ids': issue_data()['selection']['selected_ids'],
        'excluded_from_articles': {'article-04': 'Reserved for sourced study; article-10 uses saved copy/image instead; capture unchanged'},
        'study_source_url': print_issue(issue_data())['supporting_sections'][2]['source_url'],
        'print_highlight_source_urls': [h['links'][0]['url'] for h in print_issue(issue_data())['opening']['highlights']],
        'study_checks': study_results, 'main_separator_y_mm': separators,
        'caption_checks': caption_results,
        'editorial_dictionaries': DICTIONARIES,
        'pages': 2, 'paper_mm': [279, 432], 'safe_margin_mm': 14,
        'chrome': chrome, 'fonts_embedded': sorted(embedded), 'images': images, 'slots': slots,
        'positive_checks': ['selected source paragraphs/titles/table cells standardized with shared dictionaries', 'plain-text source credits; exact requested image caption omitted only in print',
                             'study reserved and sourced; empty when ineligible', 'large standalone week with year stacked centered; side date',
                              'exact centered summary with separator after opening', 'all references labelled المصدر exactly once; saved image alt/provenance and other captions preserved',
                             'justified prose with natural final lines', 'aligned main separators', 'both page numbers and exact labels/disclaimer',
                             'three final selected articles', 'shared six-column edges', 'no module/leaf overlap', 'normal composition', 'short opening', 'PDF text safe area',
                            'custom fonts used', 'embedded vector fonts', 'no PDF links/annotations/widgets'],
        'negative_checks': negative, 'source_sha256': hashes, 'screen_checks': screen_checks,
        'synthetic_lowdpi_check': synthetic,
        'press_ready': False, 'reason': 'Editorial and actual-size physical/duplex approval pending.' + (' Images below 150 dpi.' if any(i['dpi'] < 150 for i in images) else ''),
        'pdf_bytes': (OUT / 'prototype.pdf').stat().st_size}
    (OUT / 'checks.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    if '--diagnose' in sys.argv:
        asyncio.run(diagnose())
    else:
        asyncio.run(self_check() if '--self-check' in sys.argv else run())
