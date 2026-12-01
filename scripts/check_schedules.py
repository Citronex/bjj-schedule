"""Compare schedule images; never modify the calendar or accepted baselines."""
import argparse
import hashlib
import io
import json
import shutil
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
import time
import urllib.request
from pathlib import Path

from PIL import Image, ImageChops, ImageOps

ROOT = Path(__file__).resolve().parents[1]


def fetch(url):
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, headers={
                'User-Agent': 'BJJ-Schedule-Monitor/1.0', 'Cache-Control': 'no-cache'})
            with urllib.request.urlopen(request, timeout=30) as response:
                data = response.read(15 * 1024 * 1024 + 1)
            if len(data) > 15 * 1024 * 1024:
                raise ValueError('Image exceeds 15 MB limit')
            return data
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


class ScheduleImages(HTMLParser):
    def __init__(self, page, pattern, image_class=None, allowed_hosts=None):
        super().__init__()
        self.page = page
        self.pattern = re.compile(pattern, re.I)
        self.image_class = image_class
        self.allowed_hosts = allowed_hosts or [urlparse(page).hostname]
        self.urls = []

    def handle_starttag(self, tag, attrs):
        if tag != 'img':
            return
        attrs = dict(attrs)
        if self.image_class and self.image_class not in attrs.get('class', '').split():
            return
        src = attrs.get('data-src') or attrs.get('src', '')
        url = urljoin(self.page, src)
        if not self.pattern.search(urlparse(url).path):
            return
        # Prefer the largest advertised width; never guess a full-size URL.
        candidates = []
        for candidate in (attrs.get('data-srcset') or attrs.get('srcset', '')).split(','):
            parts = candidate.split()
            if len(parts) == 2 and re.fullmatch(r'\d+w', parts[1]):
                candidates.append((int(parts[1][:-1]), urljoin(self.page, parts[0])))
        if candidates:
            url = max(candidates, key=lambda item: item[0])[1]
        if urlparse(url).scheme != 'https' or urlparse(url).hostname not in self.allowed_hosts:
            raise ValueError('Unexpected schedule image host; review source configuration')
        if url not in self.urls:
            self.urls.append(url)


def resolve_url(source, fetcher):
    if not source.get('page'):
        return source['url']
    parser = ScheduleImages(source['page'], source['image_path_pattern'],
                            source.get('image_class'), source.get('allowed_image_hosts'))
    parser.feed(fetcher(source['page']).decode('utf-8'))
    expected = source.get('expected_image_count', 1)
    if len(parser.urls) != expected:
        raise ValueError(f'Expected {expected} schedule images on page, found {len(parser.urls)}; no fallback to old URL')
    return parser.urls[source.get('image_index', 0)]


def decode(data):
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        return ImageOps.exif_transpose(image).convert('RGB')


def compare(before, after):
    # Same-size decoded pixels ignore PNG metadata and lossless re-encoding.
    # Resize only to align images; even tiny visible edits trigger review.
    if before.size != after.size:
        after = after.resize(before.size, Image.Resampling.LANCZOS)
    diff = ImageChops.difference(before, after)
    channels = diff.split()
    maximum = ImageChops.lighter(ImageChops.lighter(channels[0], channels[1]), channels[2])
    mask = maximum.point(lambda value: 255 if value > 12 else 0)
    pixels = mask.histogram()[255]
    return pixels > 0, pixels, diff


def check(sources, baselines, output, fetcher=fetch):
    output.mkdir(parents=True, exist_ok=True)
    results = []
    for source in sources:
        result = {'id': source['id'], 'name': source['name'], 'url': source['url']}
        try:
            baseline = baselines / (source['id'] + '.png')
            before = decode(baseline.read_bytes())
            url = resolve_url(source, fetcher)
            result.update(url=url, page=source.get('page'))
            data = fetcher(url)
            after = decode(data)
            folder = output / source['id']
            folder.mkdir(exist_ok=True)
            shutil.copyfile(baseline, folder / 'before.png')
            after.save(folder / 'after.png')
            changed, pixels, diff = compare(before, after)
            result.update(status='changed' if changed else 'unchanged', changed_pixels=pixels,
                          sha256=hashlib.sha256(data).hexdigest(), size=list(after.size))
            if changed:
                diff.save(folder / 'diff.png')
        except Exception as error:
            result.update(status='error', error=str(error))
        results.append(result)
    report = {'results': results, 'needs_review': any(r['status'] != 'unchanged' for r in results)}
    (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=ROOT / 'monitor-output')
    args = parser.parse_args()
    sources = json.loads((ROOT / 'monitor/sources.json').read_text())
    report = check(sources, ROOT / 'monitor/baselines', args.output)
    for result in report['results']:
        print(f"{result['name']}: {result['status']}")
    # The workflow uploads evidence and creates/updates an issue before failing.
    return 0


if __name__ == '__main__':
    main()
