"""Offline Classic print renderer. Run with APP_TOKEN; HTTP listens on port 8010.

compose(composition, images) returns self-contained HTML; render(html) returns
(PDF bytes, checks). Rendering uses only frozen HTML, never current assets/copy.
render(html, preview=True) permits layout overflow with fits/layout_errors checks.
Validation failures are ValueError; HTTP errors never include browser diagnostics.
"""

import base64
import binascii
import hmac
from html import escape
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import threading


VERSION = "classic-newspaper-v3"
VERSIONS = {"classic-newspaper-v1", "classic-newspaper-v2", VERSION}
ROOT = Path(__file__).resolve().parents[2]
MAX_REQUEST = 32 * 1024 * 1024
RENDER_TIMEOUT = 60
SLOTS = {"front-lead": "lead", "back-main": "back_main", "back-support": "back_support"}
KNOWLEDGE = {"number": "رقم يهمك", "study": "دراسة على الماشي", "medical": "معلومة طبية",
             "seasonal": "نصيحة موسمية", "history": "في مثل هذا الأسبوع"}
# ponytail: one render per service; scale independent service instances if needed.
WORK_LOCK = threading.Lock()
LAYOUT_ERRORS = {'Slot outside 14mm safe area', 'Text/image overflow; shorten or rearrange explicitly',
                 'Overlapping editorial slots', 'Overlapping text/image ink'}


def object_fields(value, fields):
    if not isinstance(value, dict) or set(value) != set(fields):
        raise ValueError("Missing or unknown fields")


def string(value, limit=20000):
    if not isinstance(value, str) or len(value) > limit or any(
        ord(c) < 32 and c not in "\n\r\t" for c in value
    ) or any(0xD800 <= ord(c) <= 0xDFFF for c in value):
        raise ValueError("Invalid or oversized text")
    return value


def text(value):
    """Escape without rewriting editorial copy; isolate mixed Latin/numeric runs."""
    pattern = r"[A-Za-z0-9]+(?:[ .,\u00a0&:/%+−–—’'()\-]+[A-Za-z0-9]+)*%?"
    parts, end = [], 0
    for match in re.finditer(pattern, value):
        parts.extend((escape(value[end:match.start()]), '<bdi dir="ltr">' + escape(match.group()) + '</bdi>'))
        end = match.end()
    return ''.join(parts) + escape(value[end:])


def paragraph(value):
    return '\n\n'.join('<p>' + text(part) + '</p>' for part in value.split('\n\n')) if value else ''


def credit(value):
    return '<small class="source">المصدر: ' + text(value) + '</small>' if value else ''


def data_url(raw, mime):
    return 'data:' + mime + ';base64,' + base64.b64encode(raw).decode('ascii')


def embedded(value, font=False):
    allowed = r'font/(?:ttf|woff2)' if font else r'image/(?:png|jpeg|webp)'
    if not isinstance(value, str) or len(value) > 14 * 1024 * 1024:
        raise ValueError("Invalid embedded resource")
    match = re.fullmatch(r'data:(' + allowed + r');base64,([A-Za-z0-9+/=]+)', value)
    if not match:
        raise ValueError("Only embedded base64 resources are accepted")
    try:
        raw = base64.b64decode(match[2], validate=True)
    except (ValueError, binascii.Error):
        raise ValueError("Invalid embedded resource") from None
    if not raw or len(raw) > 10 * 1024 * 1024:
        raise ValueError("Invalid embedded resource size")
    if font:
        return raw
    from PIL import Image
    try:
        with Image.open(BytesIO(raw)) as image:
            if image.width * image.height > 40000000 or image.format not in {"PNG", "JPEG", "WEBP"}:
                raise ValueError
            if image.format != {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}[match[1]]:
                raise ValueError
            if getattr(image, 'n_frames', 1) != 1:
                raise ValueError
            image.load()
            return image.size
    except Exception:
        raise ValueError("Embedded image cannot be decoded") from None


def illustrated_copy(item, fields):
    """Legacy brief/study JSON remains valid; only their added fields default."""
    optional = {'article_id': None, 'image_url': '', 'image_alt': '', 'caption': ''}
    if not isinstance(item, dict) or not set(fields) <= set(item) or set(item) - set(fields) - set(optional):
        raise ValueError("Missing or unknown fields")
    item = {**optional, **item}
    if item['article_id'] is not None and (type(item['article_id']) is not int or item['article_id'] < 1):
        raise ValueError("Invalid article identity")
    for key, value in item.items():
        if key != 'article_id':
            string(value)
    return item


def selected_figure(item, images, used_images):
    if not item['image_url']:
        if item['caption'] or item['image_alt']:
            raise ValueError("Image caption/alt requires a selected image")
        return ''
    if item['image_url'] not in images:
        raise ValueError("Selected image missing from images map")
    used_images.add(item['image_url'])
    width, height = embedded(images[item['image_url']])
    return (f'<figure><img class="photo" src="{images[item["image_url"]]}" width="{width}" height="{height}" '
            f'alt="{escape(item["image_alt"], quote=True)}">'
            + ('<figcaption>' + text(item['caption']) + '</figcaption>' if item['caption'] else '') + '</figure>')


def surveillance_copy(c):
    cumulative = c['surveillance_format'] == 'cumulative'
    keys = ('place', 'disease', 'figure') if cumulative else ('disease', 'place', 'figure')
    headers = ('الدولة', 'المرض', 'العدد المجمع') if cumulative else ('المرض', 'المكان', 'الأرقام المعلنة')
    rows = []
    for row in c['surveillance']:
        object_fields(row, ('disease', 'place', 'figure'))
        values = [string(row[key]) for key in keys]
        rows.append(('<tr>' + ''.join('<td>' + text(value) + '</td>' for value in values) + '</tr>',
                     sum(len(value) + 60 * value.count('\n') for value in values)))
    note = string(c['surveillance_note'], limit=100000)
    heading = '<h3>رصد الأوبئة</h3>'

    def table(items):
        return ('<table><thead><tr>' + ''.join('<th>' + label + '</th>' for label in headers)
                + '</tr></thead><tbody>' + ''.join(items) + '</tbody></table>') if items else ''

    if len(rows) <= 6 and sum(cost for _, cost in rows) + len(note) <= 480 and len(note) <= 180:
        return (heading + table([row for row, _ in rows]) + paragraph(note) if rows or note else ''), ''
    pages, batch, cost = [], [], 0
    for row, size in rows:
        if batch and (len(batch) == 10 or cost + size > 1800):
            pages.append(table(batch))
            batch, cost = [], 0
        batch.append(row)
        cost += size
    if batch:
        pages.append(table(batch))
    if note and pages and cost + len(note) + 90 * note.count('\n') <= 1800:
        pages[-1] += paragraph(note)
        note = ''
    # Preserve all note characters, splitting at whitespace where possible.
    while note:
        end = min(1800, len(note))
        for index, newline in enumerate(re.finditer('\n', note[:end]), 1):
            if newline.end() + 90 * index > 1800:
                end = max(1, newline.start())
                break
        if end < len(note):
            for separator in ('\n\n', '\n', ' '):
                boundary = note.rfind(separator, 0, end)
                if boundary >= 0:
                    end = boundary + len(separator)
                    break
        pages.append(paragraph(note[:end]))
        note = note[end:]
    sheets = []
    for number, content in enumerate(pages, 3):
        sheets.append(f'<section class="sheet continuation" aria-label="رصد الأوبئة — الصفحة {number}">'
            f'<header class="continuation-head" data-slot="C-{number}-masthead">'
            '<h2>رصد الأوبئة — تتمة</h2><p>' + text(c['title']) + ' · ' + text(c['date_label']) + '</p></header>'
            f'<section class="surveillance-continuation" data-slot="C-{number}-content">{content}</section>'
            f'<footer class="footer" data-slot="C-{number}-footer">'
            f'<p class="page-number" aria-label="الصفحة {number}">{number}</p></footer></section>')
    return heading + '<p>الجدول الكامل وملاحظاته في صفحات التتمة، بدءًا من الصفحة 3.</p>', ''.join(sheets)


def compose(composition, images):
    if not isinstance(composition, dict):
        raise ValueError("Missing or unknown fields")
    composition = {'surveillance_note': '', 'surveillance_format': 'legacy', **composition}
    object_fields(composition, ('layout', 'title', 'year', 'week', 'date_label', 'opening',
                                'articles', 'highlights', 'surveillance', 'surveillance_note',
                                'surveillance_format', 'knowledge'))
    c = composition
    if c['layout'] != 'classic-newspaper' or c['surveillance_format'] not in ('legacy', 'cumulative'):
        raise ValueError("Unknown layout")
    if type(c['year']) is not int or not 1 <= c['year'] <= 9999 or type(c['week']) is not int or not 1 <= c['week'] <= 53:
        raise ValueError("Invalid year or week")
    for field in ('title', 'date_label', 'opening'):
        string(c[field])
    if not isinstance(images, dict) or len(images) > 9:
        raise ValueError("Invalid images map")
    for key, value in images.items():
        string(key)
        embedded(value)
    for field, limit in (('articles', 3), ('highlights', 5), ('surveillance', None)):
        if not isinstance(c[field], list) or (limit is not None and len(c[field]) > limit):
            raise ValueError("Invalid article/highlight/surveillance count")
    values = {name: '' for name in SLOTS.values()}
    used_slots, used_ids, used_images = set(), set(), set()
    for a in c['articles']:
        object_fields(a, ('id', 'slot', 'headline', 'body', 'source', 'image_url', 'image_alt', 'caption'))
        for field in ('slot', 'headline', 'body', 'source', 'image_url', 'image_alt', 'caption'):
            string(a[field])
        if a['slot'] not in SLOTS or a['slot'] in used_slots or type(a['id']) is not int or a['id'] < 1 or a['id'] in used_ids:
            raise ValueError("Invalid or repeated article identity/slot")
        used_slots.add(a['slot'])
        used_ids.add(a['id'])
        figure = selected_figure(a, images, used_images)
        values[SLOTS[a['slot']]] = (f'<h2 data-article-id="{a["id"]}">{text(a["headline"])}</h2>' + figure
                                   + '<div class="copy">' + paragraph(a['body']) + credit(a['source']) + '</div>')
    highlights = []
    for i in range(5):
        content = ''
        if i < len(c['highlights']):
            h = illustrated_copy(c['highlights'][i], ('headline', 'body', 'source'))
            figure = selected_figure(h, images, used_images)
            if any(h.values()):
                identity = f' data-article-id="{h["article_id"]}"' if h['article_id'] is not None else ''
                content = '<h3' + identity + '>' + text(h['headline']) + '</h3>' + figure + paragraph(h['body']) + credit(h['source'])
        highlights.append(f'<section class="brief" data-slot="F-brief-{i+1}">{content}</section>')
    surveillance, continuation = surveillance_copy(c)
    object_fields(c['knowledge'], KNOWLEDGE)
    knowledge = {}
    for kind, label in KNOWLEDGE.items():
        item = c['knowledge'][kind]
        figure, identity = '', ''
        if kind == 'study':
            item = illustrated_copy(item, ('body', 'source'))
            figure = selected_figure(item, images, used_images)
            identity = f' data-article-id="{item["article_id"]}"' if item['article_id'] is not None else ''
        else:
            object_fields(item, ('body', 'source'))
            for value in item.values():
                string(value)
        if kind in ('medical', 'seasonal', 'history') and not item['body'].strip():
            item = {**item, 'body': '[يُضاف المحتوى ومصدره لاحقًا]'}
        content = '<h3' + identity + '>' + label + '</h3>' + figure + paragraph(item['body']) + credit(item['source']) if any(item.values()) else ''
        knowledge[kind] = f'<section class="knowledge-item {kind}" data-slot="B-{kind}">{content}</section>'
    if used_images != set(images):
        raise ValueError("Unselected images in images map")
    assets = {'logo': ('docs/brand/Logov2/nobg/logos/logo-512-512x512.png', 'image/png'),
              'text': ('deployment/smoke-branding/fonts/Arsenica-Arabic-Antiqua-Demibold.ttf', 'font/ttf'),
              'digits': ('deployment/smoke-branding/fonts/thmanyahsans-Bold.woff2', 'font/woff2')}
    values.update({key: data_url((ROOT / path).read_bytes(), mime) for key, (path, mime) in assets.items()})
    values.update(title=escape(c['title']), masthead_title=text(c['title']),
                  week=str(c['week']), year=str(c['year']), date=text(c['date_label']),
                  opening=paragraph(c['opening']), highlights=''.join(highlights),
                  knowledge=('<section class="knowledge-column">' + knowledge['number'] + knowledge['seasonal'] + '</section>'
                             + knowledge['study'] + knowledge['medical'] + knowledge['history']),
                  surveillance='<section class="surveillance" data-slot="F-surveillance">' + surveillance + '</section>',
                  continuation=continuation)
    template = Path(__file__).with_name('runtime-template.html').read_text(encoding='utf-8')
    # Single pass: editor strings containing {{...}} remain literal editorial text.
    markup = re.sub(r'\{\{([a-z_]+)\}\}', lambda m: values[m[1]], template)
    if len(markup.encode('utf-8')) > MAX_REQUEST:
        raise ValueError("Composed HTML exceeds size limit")
    return markup


class FrozenHTML(HTMLParser):
    """Strict inert markup; network is independently blocked by the browser."""

    TAGS = set('html head meta title style body main section header article footer h1 h2 h3 p bdi div figure img figcaption small table thead tbody tr th td'.split())
    ATTRS = {'class', 'lang', 'dir', 'charset', 'aria-label', 'data-slot', 'data-article-id', 'data-template-version', 'src', 'alt', 'width', 'height'}
    VOID = {'meta', 'img'}
    PARENTS = {'html': {None}, 'head': {'html'}, 'body': {'html'},
               'meta': {'head'}, 'title': {'head'}, 'style': {'head'}, 'main': {'body'},
               'section': {'main', 'section'}, 'header': {'section'}, 'footer': {'section'},
               'article': {'section'}, 'h1': {'header'}, 'h2': {'header', 'article', 'section'},
               'h3': {'section'}, 'p': {'div', 'section', 'header', 'footer'},
               'div': {'header', 'article'}, 'figure': {'article'}, 'img': {'header', 'figure'},
               'figcaption': {'figure'}, 'small': {'div', 'section'},
               'bdi': {'h1', 'h2', 'h3', 'p', 'small', 'figcaption', 'td', 'th'},
               'table': {'section'}, 'thead': {'table'}, 'tbody': {'table'},
               'tr': {'thead', 'tbody'}, 'th': {'tr'}, 'td': {'tr'}}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.styles, self.counts = [], [], {}
        self.attributes = []
        self.nodes = 0
        self.doctype = False
        self.version = None

    def handle_decl(self, decl):
        if decl.lower() != 'doctype html' or self.doctype or self.stack:
            raise ValueError("Invalid HTML document")
        self.doctype = True

    def handle_starttag(self, tag, attrs):
        self.nodes += 1
        if tag not in self.TAGS or self.nodes > (100000 if self.version == VERSION else 2000) or len(self.stack) > 30:
            raise ValueError("Invalid HTML element or document size")
        parent = self.stack[-1] if self.stack else None
        section = self.attributes[-1] if self.attributes else {}
        illustrated_section = (section.get('data-slot') in {f'F-brief-{i}' for i in range(1, 6)}
                               and 'brief' in section.get('class', '').split()) or (
                                   section.get('data-slot') == 'B-study' and
                                   {'knowledge-item', 'study'} <= set(section.get('class', '').split()))
        if parent not in self.PARENTS[tag] and not (tag == 'figure' and parent == 'section' and self.version in {'classic-newspaper-v2', VERSION} and illustrated_section):
            raise ValueError("Invalid HTML nesting")
        if len(dict(attrs)) != len(attrs) or any(k not in self.ATTRS or v is None for k, v in attrs):
            raise ValueError("Invalid HTML attributes")
        attributes = dict(attrs)
        if 'data-template-version' in attributes:
            if tag != 'main' or attributes['data-template-version'] not in VERSIONS:
                raise ValueError("Unknown frozen template")
            self.version = attributes['data-template-version']
        if 'src' in attributes:
            if tag != 'img':
                raise ValueError("Unembedded resource")
            embedded(attributes['src'])
        if tag == 'img' and 'src' not in attributes:
            raise ValueError("Missing embedded image")
        if tag == 'meta' and attributes != {'charset': 'utf-8'}:
            raise ValueError("Invalid HTML metadata")
        if tag in ('html', 'head', 'body', 'title', 'style', 'main'):
            self.counts[tag] = self.counts.get(tag, 0) + 1
            if self.counts[tag] != 1:
                raise ValueError("Invalid HTML document structure")
        if tag not in self.VOID:
            self.stack.append(tag)
            self.attributes.append(attributes)

    def handle_startendtag(self, tag, attrs):
        if tag not in self.VOID:
            raise ValueError("Invalid self-closing HTML")
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if not self.stack or self.stack.pop() != tag:
            raise ValueError("Unbalanced HTML")
        self.attributes.pop()

    def handle_data(self, value):
        if self.stack and self.stack[-1] == 'style':
            self.styles.append(value)
        elif value.strip() and (not self.stack or self.stack[-1] in {'html', 'head', 'body', 'main'}):
            raise ValueError("Text outside printable slots")

    def handle_comment(self, data):
        raise ValueError("HTML comments are not part of the frozen template")

    def unknown_decl(self, data):
        raise ValueError("Invalid HTML declaration")


def validate_html(markup):
    if not isinstance(markup, str) or not markup or len(markup.encode('utf-8')) > MAX_REQUEST:
        raise ValueError("Invalid or oversized HTML")
    parser = FrozenHTML()
    try:
        parser.feed(markup)
        parser.close()
    except (RecursionError, UnicodeError):
        raise ValueError("Invalid HTML") from None
    if parser.stack or not parser.doctype or any(parser.counts.get(k) != 1 for k in ('html', 'head', 'body', 'title', 'style', 'main')):
        raise ValueError("Incomplete HTML document")
    if parser.version not in VERSIONS:
        raise ValueError("Unknown frozen template")
    css = ''.join(parser.styles)
    urls = re.findall(r'url\(\s*"([^"]+)"\s*\)', css, re.I)
    if len(urls) != 2:
        raise ValueError("Exactly two embedded fonts required")
    for url in urls:
        embedded(url, font=True)
    stripped = re.sub(r'url\(\s*"[^"]+"\s*\)', '', css, flags=re.I)
    if ('\\' in stripped or '/*' in stripped or '<' in stripped or
        re.search(r'url|local\s*\(|@import|image-set|expression|@namespace|@supports|@keyframes|animation|transition', stripped, re.I)):
        raise ValueError("Unembedded or active CSS resource")
    return parser.version


# Text ranges detect overflow even when a fixed-height parent box still fits.
GEOMETRY = r"""() => {
  const errors = new Set(), mm = 96/25.4;
  const fail = s => errors.add(s);
  const inside = (r,b) => r.left >= b.left-1 && r.right <= b.right+1 && r.top >= b.top-1 && r.bottom <= b.bottom+1;
  const overlaps = (a,b) => Math.min(a.right,b.right)-Math.max(a.left,b.left)>1 && Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>1;
  const rects = el => {
    if(el.tagName==='IMG') return [el.getBoundingClientRect()];
    const walker=document.createTreeWalker(el,NodeFilter.SHOW_TEXT), result=[];
    while(walker.nextNode()) {
      // Hanging whitespace has no ink; measure every non-whitespace run instead.
      for(const match of walker.currentNode.textContent.matchAll(/\S+/g)) {
        const range=document.createRange(); range.setStart(walker.currentNode,match.index);
        range.setEnd(walker.currentNode,match.index+match[0].length); result.push(...range.getClientRects());
      }
    }
    return result;
  };
  const expected = ['F-masthead','F-summary','F-opening','F-lead','F-headlines','F-footer',
    'F-brief-1','F-brief-2','F-brief-3','F-brief-4','F-brief-5','F-surveillance',
    'B-masthead','B-main','B-support','B-knowledge','B-footer','B-number','B-study','B-medical','B-seasonal','B-history'];
  const sheets=[...document.querySelectorAll('.sheet')];
  const version=document.querySelector('main')?.dataset.templateVersion;
  const continuation=version==='classic-newspaper-v3';
  if(!['classic-newspaper-v1','classic-newspaper-v2','classic-newspaper-v3'].includes(version)) fail('Unknown frozen template');
  if(sheets.length<2 || (!continuation && sheets.length!==2) || !sheets[0]?.matches('.front') || !sheets[1]?.matches('.back')) fail('Exactly front and back sheets required');
  if(continuation) for(let i=2;i<sheets.length;i++) {
    const names=['masthead','content','footer'].map(name=>`C-${i+1}-${name}`);
    expected.push(...names);
    if(!sheets[i].matches('.continuation') || names.some(name=>sheets[i].querySelectorAll(`[data-slot="${name}"]`).length!==1)) fail('Invalid continuation sheet');
  }
  const slots=[...document.querySelectorAll('[data-slot]')];
  if(slots.length!==expected.length || expected.some(n=>slots.filter(e=>e.dataset.slot===n).length!==1)) fail('Missing or repeated editorial slots');
  if(JSON.stringify([...document.querySelectorAll('.page-number')].map(e=>e.textContent))!==JSON.stringify(sheets.map((_,i)=>String(i+1)))) fail('Sequential page numbers required');
  if(sheets.some((sheet,i)=>sheet.querySelectorAll('.page-number').length!==1 || sheet.querySelector('.footer .page-number')?.textContent!==String(i+1))) fail('Page number outside its footer');
  if(sheets.some(sheet=>sheet.parentElement!==document.querySelector('main'))) fail('Invalid sheet nesting');
  if(document.body.textContent!==document.querySelector('main')?.textContent && document.body.textContent.trim()!==document.querySelector('main')?.textContent.trim()) fail('Content outside print sheets');
  for(const sheet of sheets) {
    const box=sheet.getBoundingClientRect(), safe={left:box.left+14*mm,right:box.right-14*mm,top:box.top+14*mm,bottom:box.bottom-14*mm};
    if(Math.abs(box.width/mm-279)>.1 || Math.abs(box.height/mm-432)>.1) fail('Incorrect paper dimensions');
    const modules=[...sheet.querySelectorAll('[data-slot]')];
    for(const slot of modules) {
      const b=slot.getBoundingClientRect();
      if(!inside(b,safe)) fail('Slot outside 14mm safe area');
      for(const el of [slot,...slot.querySelectorAll('*')]) {
        if(!inside(el.getBoundingClientRect(),b) || rects(el).some(r=>!inside(r,b))) fail('Text/image overflow; shorten or rearrange explicitly');
      }
    }
    for(let i=0;i<modules.length;i++) for(const other of modules.slice(i+1)) {
      const a=modules[i];
      if(!a.contains(other) && !other.contains(a) && overlaps(a.getBoundingClientRect(),other.getBoundingClientRect())) fail('Overlapping editorial slots');
    }
    const leaves=[...sheet.querySelectorAll('h1,h2,h3,p,small,figcaption,th,td,img')];
    const boxes=leaves.map(rects);
    for(let i=0;i<leaves.length;i++) for(let j=i+1;j<leaves.length;j++) {
      if(leaves[i].contains(leaves[j]) || leaves[j].contains(leaves[i])) continue;
      if(boxes[i].some(a=>boxes[j].some(b=>overlaps(a,b)))) fail('Overlapping text/image ink');
    }
  }
  for(const el of document.querySelectorAll('body,main,.sheet,.sheet *')) {
    const s=getComputedStyle(el);
    if(s.display==='none' || s.visibility!=='visible' || parseFloat(s.opacity)!==1 || (el.tagName!=='IMG' && (['hidden','clip'].includes(s.overflowX) || ['hidden','clip'].includes(s.overflowY))) || s.textOverflow==='ellipsis' || s.webkitLineClamp!=='none' || s.transform!=='none' || s.zoom!=='1' || s.clipPath!=='none' || s.contentVisibility==='hidden') fail('Clipping, hidden content or shrinking forbidden');
    if(s.scale && s.scale!=='none') fail('Clipping, hidden content or shrinking forbidden');
    for(const pseudo of ['::before','::after']) if(!['none','normal','""'].includes(getComputedStyle(el,pseudo).content)) fail('Generated print content forbidden');
    if(el.textContent.trim() && (s.color==='rgba(0, 0, 0, 0)' || s.color===s.backgroundColor)) fail('Invisible print text');
  }
  for(const el of document.querySelectorAll('.opening p,.copy p,.brief p,.knowledge-item p')) {
    if(parseFloat(getComputedStyle(el).fontSize)<13*96/72-.1) fail('Body text below 13pt');
  }
  const knowledge=document.querySelector('.knowledge'), lead=document.querySelector('.lead .copy');
  if(!knowledge || getComputedStyle(knowledge).gridTemplateColumns.split(' ').length!==3) fail('Three-column knowledge required');
  if(lead && getComputedStyle(lead).columnCount!=='2') fail('Ruled lead columns required');
  if(slots.some(e=>!e.closest('.sheet'))) fail('Slot outside sheets');
  const images=[...document.images].map(i=>{
    const r=i.getBoundingClientRect(), dpi=Math.min(i.naturalWidth/(r.width/96),i.naturalHeight/(r.height/96));
    if(!i.complete || !i.naturalWidth || !i.naturalHeight) fail('Image failed to load');
    if(dpi<150) fail('Image resolution below 150 DPI');
    if(Math.abs(r.width/r.height-i.naturalWidth/i.naturalHeight)>.005 || (i.classList.contains('photo') && getComputedStyle(i).objectFit!=='contain')) fail('Image cropping or stretching forbidden');
    return {dpi:Math.round(dpi*10)/10,width:i.naturalWidth,height:i.naturalHeight};
  });
  if(!document.querySelector('.logo') || images.length>(version==='classic-newspaper-v1'?4:10)) fail('Invalid print images');
  return {errors:[...errors],images,pages:sheets.length};
}"""


def validate_pdf(raw, *, preview=False, expected_pages=2):
    import fitz
    try:
        pdf = fitz.open(stream=raw, filetype='pdf')
    except Exception:
        raise ValueError("Invalid PDF output") from None
    errors = set()
    with pdf:
        pages = len(pdf)
        if len(pdf) != expected_pages:
            errors.add("PDF must contain exactly two pages" if expected_pages == 2 else "PDF page count differs from frozen sheets")
        if pdf.embfile_count() or pdf.get_toc() or pdf.is_form_pdf:
            raise ValueError("PDF digital features forbidden")
        fonts = set()
        for page in pdf:
            if abs(page.rect.width*25.4/72-279) > .2 or abs(page.rect.height*25.4/72-432) > .2:
                raise ValueError("Incorrect PDF paper dimensions")
            if page.get_links() or list(page.annots() or []) or list(page.widgets() or []):
                raise ValueError("PDF links/annotations/widgets forbidden")
            if not page.get_text().strip():
                raise ValueError("PDF selectable text missing")
            for word in page.get_text('words'):
                if word[0] < 13.5*72/25.4 or word[1] < 13.5*72/25.4 or word[2] > (279-13.5)*72/25.4 or word[3] > (432-13.5)*72/25.4:
                    errors.add("PDF text outside safe area")
            for font in page.get_fonts(full=True):
                name, _, kind, data = pdf.extract_font(font[0])
                if kind == 'Type3':
                    # Chrome may embed Thmanyah WOFF2 as selectable vector CharProcs.
                    refs = re.findall(r'(\d+) 0 R', pdf.xref_get_key(font[0], 'CharProcs')[1])
                    if not refs or pdf.xref_get_key(font[0], 'ToUnicode')[0] != 'xref':
                        raise ValueError("PDF vector font missing glyphs")
                    for ref in refs:
                        glyph = pdf.xref_stream(int(ref))
                        if not glyph or b'd1' not in glyph or b'Do' in glyph:
                            raise ValueError("PDF font is not embedded vector text")
                    descriptor = int(pdf.xref_get_key(font[0], 'FontDescriptor')[1].split()[0])
                    name = pdf.xref_get_key(descriptor, 'FontName')[1]
                elif not data:
                    raise ValueError("PDF font not embedded")
                fonts.add(name)
        if not any('Arsenica' in f for f in fonts) or not any('thmanyah' in f.lower() for f in fonts):
            raise ValueError("PDF brand fonts missing")
        # Catch document actions, JavaScript, rich media and attachments as well as links.
        for xref in range(1, pdf.xref_length()):
            if re.search(r'/(?:JavaScript|JS|OpenAction|AA|Launch|RichMedia|Movie|Sound|EmbeddedFiles)\b', pdf.xref_object(xref)):
                raise ValueError("PDF digital features forbidden")
    if errors and not preview:
        raise ValueError('; '.join(sorted(errors)))
    return {'pages': pages, 'paper_mm': [279, 432], 'safe_margin_mm': 14, 'fonts_embedded': True,
            'digital_features': False, 'fits': not errors, 'layout_errors': sorted(errors)}


def render_document(markup, *, preview=False):
    """Worker entry: no network, page scripts, current templates, or current assets."""
    version = validate_html(markup)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get('CHROME_BIN', '/opt/google/chrome/chrome'),
                                    args=['--no-sandbox', '--disable-dev-shm-usage', '--disable-background-networking'],
                                    headless=True, timeout=15000)
        try:
            context = browser.new_context(java_script_enabled=False, service_workers='block',
                                          viewport={'width': 1100, 'height': 1700})
            blocked = []
            def abort(route):
                blocked.append(True)
                route.abort()
            context.route('**/*', abort)
            page = context.new_page()
            page.set_default_timeout(10000)
            page.emulate_media(media='print')
            page.set_content(markup, wait_until='load', timeout=15000)
            try:
                page.evaluate("""async () => {
                  await document.fonts.ready;
                  await document.fonts.load('600 16px "Print Text"','الصحة WHO');
                  await document.fonts.load('700 16px "Print Digits"','2026');
                  await Promise.all([...document.images].map(i=>i.decode()));
                  for(const family of ['Print Text','Print Digits'])
                    if(![...document.fonts].some(f=>f.family===family && f.status==='loaded')) throw Error('font');
                }""")
            except Exception:
                raise ValueError("Embedded font/image failed to load") from None
            report = page.evaluate(GEOMETRY)
            if report['errors'] and (not preview or set(report['errors']) - LAYOUT_ERRORS):
                raise ValueError('; '.join(report['errors'])[:240])
            # Verify the fonts actually shaping text, not merely loaded font faces.
            cdp = context.new_cdp_session(page)
            cdp.send('DOM.enable')
            cdp.send('CSS.enable')
            document = cdp.send('DOM.getDocument', {'depth': -1})
            nodes = cdp.send('DOM.querySelectorAll', {'nodeId': document['root']['nodeId'],
                'selector': '.sheet h1,.sheet h2,.sheet h3,.sheet p,.sheet small,.sheet bdi,.sheet figcaption,.sheet th,.sheet td'})
            fonts = [font for node in nodes['nodeIds']
                     for font in cdp.send('CSS.getPlatformFontsForNode', {'nodeId': node})['fonts']]
            if not fonts or any(not f['isCustomFont'] for f in fonts):
                raise ValueError("Unembedded fallback font used")
            raw = page.pdf(prefer_css_page_size=True, print_background=True, display_header_footer=False,
                           scale=1, tagged=False, outline=False)
            if blocked:
                raise ValueError("Network resources forbidden")
            checks = validate_pdf(raw, preview=preview, expected_pages=report['pages'])
            errors = sorted(set(checks['layout_errors']) | set(report['errors']))
            checks.update(template_version=version, images=report['images'], fits=not errors, layout_errors=errors)
            return raw, checks
        finally:
            browser.close()


def render(markup, *, preview=False):
    """Hard wall-clock deadline includes browser startup, checks and PDF export."""
    if not isinstance(markup, str) or not markup or len(markup.encode('utf-8')) > MAX_REQUEST:
        raise ValueError("Invalid or oversized HTML")
    env = {k: v for k, v in os.environ.items() if k in ('PATH', 'HOME', 'TMPDIR', 'TEMP', 'TMP', 'PYTHONPATH', 'CHROME_BIN', 'SYSTEMROOT')}
    with subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--render-worker', *(['--preview'] if preview else [])],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          start_new_session=True, env=env) as child:
        try:
            output, _ = child.communicate(markup.encode('utf-8'), timeout=RENDER_TIMEOUT)
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            child.communicate()
            raise ValueError("Render timed out") from None
    try:
        result = json.loads(output)
        if child.returncode or not isinstance(result, dict):
            raise ValueError
    except (ValueError, UnicodeError):
        raise ValueError("Renderer failed") from None
    if 'error' in result:
        raise ValueError(result['error'][:240])
    return base64.b64decode(result['pdf']), result['checks']


class Handler(BaseHTTPRequestHandler):
    server_version = 'PhysicalRenderer'
    sys_version = ''

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, *args):
        pass  # Neither authorization headers nor frozen editorial content go to logs.

    def send_error(self, code, message=None, explain=None):
        self.reply(422, {'error': 'Invalid HTTP request or method'})

    def reply(self, status, value, mime='application/json', checks=None):
        raw = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Connection', 'close')
        if checks is not None:
            self.send_header('X-Print-Checks', json.dumps(checks, separators=(',', ':')))
        self.end_headers()
        self.wfile.write(raw)
        self.close_connection = True

    def do_GET(self):
        if self.path == '/health':
            self.reply(200, {'status': 'ok', 'template_version': VERSION})
        else:
            self.reply(422, {'error': 'Unknown route'})

    def do_POST(self):
        token = self.server.app_token
        auth = self.headers.get('Authorization', '')
        if not hmac.compare_digest(auth.encode('utf-8'), ('Bearer ' + token).encode('utf-8')):
            self.reply(401, {'error': 'Bearer authentication required'})
            return
        if self.path not in ('/html', '/render'):
            self.reply(422, {'error': 'Unknown route'})
            return
        if not WORK_LOCK.acquire(blocking=False):
            self.reply(422, {'error': 'Renderer busy; retry the same approved input'})
            return
        try:
            if self.headers.get_content_type() != 'application/json' or self.headers.get('Transfer-Encoding'):
                raise ValueError("Expected length-delimited application/json")
            lengths = self.headers.get_all('Content-Length', [])
            if len(lengths) != 1 or not lengths[0].isdigit() or not 0 < int(lengths[0]) <= MAX_REQUEST:
                raise ValueError("Invalid or oversized request body")
            raw = self.rfile.read(int(lengths[0]))
            if len(raw) != int(lengths[0]):
                raise ValueError("Incomplete request body")
            try:
                payload = json.loads(raw, object_pairs_hook=json_object,
                                     parse_constant=lambda _: reject_json())
            except (ValueError, UnicodeError, RecursionError):
                raise ValueError("Invalid JSON body") from None
            if self.path == '/html':
                object_fields(payload, ('composition', 'images'))
                self.reply(200, {'html': compose(payload['composition'], payload['images']), 'template_version': VERSION})
            else:
                object_fields(payload, ('html', 'preview') if isinstance(payload, dict) and 'preview' in payload else ('html',))
                preview = payload.get('preview', False)
                if type(preview) is not bool:
                    raise ValueError("Preview must be a Boolean")
                pdf, checks = render(payload['html'], preview=preview)
                self.reply(200, pdf, 'application/pdf', checks)
        except ValueError as exc:
            self.reply(422, {'error': str(exc)[:240]})
        except (socket.timeout, TimeoutError):
            self.reply(422, {'error': 'Request timed out'})
        except Exception:
            self.reply(422, {'error': 'Renderer failed'})
        finally:
            WORK_LOCK.release()

    def do_PUT(self):
        self.reply(422, {'error': 'Unknown method'})

    do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = do_PUT


def reject_json():
    raise ValueError("Invalid JSON")


def json_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        reject_json()
    return result


class Server(ThreadingHTTPServer):
    # Bound reader threads too; /html and /render share the independent work lock.
    daemon_threads = True
    request_queue_size = 8

    def __init__(self, address, token):
        if not token or not token.strip():
            raise ValueError("APP_TOKEN is required")
        self.app_token = token
        self.connections = threading.BoundedSemaphore(8)
        super().__init__(address, Handler)

    def process_request(self, request, client_address):
        if not self.connections.acquire(blocking=False):
            request.close()
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.connections.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.connections.release()

    def handle_error(self, request, client_address):
        pass


if __name__ == '__main__':
    if sys.argv[1:] in (['--render-worker'], ['--render-worker', '--preview']):
        try:
            markup = sys.stdin.buffer.read(MAX_REQUEST + 1).decode('utf-8')
            pdf, checks = render_document(markup, preview='--preview' in sys.argv[1:])
            result = {'pdf': base64.b64encode(pdf).decode('ascii'), 'checks': checks}
        except ValueError as exc:
            result = {'error': str(exc)[:240]}
        except Exception:
            result = {'error': 'Renderer failed'}
        sys.stdout.write(json.dumps(result))
    else:
        token = os.environ.get('APP_TOKEN', '')
        if not token.strip():
            raise SystemExit('APP_TOKEN is required')
        Server(('0.0.0.0', 8010), token).serve_forever()
