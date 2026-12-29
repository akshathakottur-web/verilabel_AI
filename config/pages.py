import re
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles import finders
from django.http import Http404, HttpResponse

PAGES_DIR = Path(settings.BASE_DIR) / 'frontend' / 'templates'
STATIC_LINK = re.compile(r'(src|href)="(/static/[^"?]+)"')


def versioned(match):
    """/static/js/app.js  ->  /static/js/app.js?v=1766800000  (the file's last-changed time).

    A browser keeps old copies of scripts and styles, sometimes for days. When a file changes its
    link changes too, so the browser can never run a NEW page together with an OLD script."""
    url = match.group(2)
    found = finders.find(url[len('/static/'):])
    if not found:
        return match.group(0)
    return '%s="%s?v=%d"' % (match.group(1), url, Path(found).stat().st_mtime)


def page_view(request, page):
    path = PAGES_DIR / f'{page}.html'
    if not path.is_file():
        raise Http404('Page not found')
    html = STATIC_LINK.sub(versioned, path.read_text(encoding='utf-8'))
    return HttpResponse(html, content_type='text/html; charset=utf-8')
