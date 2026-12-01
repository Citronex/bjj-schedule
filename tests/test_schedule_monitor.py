import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from PIL import Image, ImageDraw, PngImagePlugin

spec = importlib.util.spec_from_file_location('monitor', Path(__file__).resolve().parents[1] / 'scripts/check_schedules.py')
monitor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitor)


def png(image, info=None):
    buffer = io.BytesIO()
    image.save(buffer, format='PNG', pnginfo=info)
    return buffer.getvalue()


class ScheduleMonitorTests(unittest.TestCase):
    def test_replacement_image_url_is_discovered_and_compared(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            old = png(Image.new('RGB', (100, 100), 'white'))
            new = png(Image.new('RGB', (100, 100), 'black'))
            (root / 'snake.png').write_bytes(old)
            source = {'id': 'snake', 'name': 'Snake', 'url': 'https://example.com/old.png',
                      'page': 'https://example.com/schedule/', 'image_path_pattern': r'/[^/]*schedule[^/]*\.png$'}
            fetched = []
            def fetch(url):
                fetched.append(url)
                return b'<img src="/uploads/new-schedule.png"><img src="/logo.png">' if url == source['page'] else new
            report = monitor.check([source], root, root / 'out', fetch)
            self.assertEqual(report['results'][0]['status'], 'changed')
            self.assertIn('https://example.com/uploads/new-schedule.png', fetched)
            self.assertNotIn(source['url'], fetched)

    def test_missing_or_ambiguous_page_never_falls_back(self):
        source = {'page': 'https://example.com/schedule/', 'url': 'https://example.com/old.png',
                  'image_path_pattern': r'schedule.*\.png$'}
        for html in [b'<img src="/logo.png">', b'<img src="/schedule-a.png"><img src="/schedule-b.png">']:
            with self.assertRaises(ValueError):
                monitor.resolve_url(source, lambda url: html)

    def test_filename_independent_discovery_uses_largest_lazy_image(self):
        source = {'page': 'https://example.com/schedule/', 'image_class': 'aligncenter',
                  'image_path_pattern': r'/uploads/.*\.png$'}
        html = b'''<img src="/uploads/header.png">
          <img class="aligncenter wp-image-99" src="/placeholder.gif"
               data-src="/uploads/random-300.png"
               data-srcset="/uploads/random-300.png 300w, /uploads/random.png 1500w">'''
        self.assertEqual(monitor.resolve_url(source, lambda url: html),
                         'https://example.com/uploads/random.png')

    def test_ordered_cdn_schedules_follow_replacement_and_guard_count(self):
        source = {'page': 'https://example.com/schedule/', 'image_class': 'alignnone',
                  'image_path_pattern': r'\.png$', 'allowed_image_hosts': ['cdn.example.com'],
                  'expected_image_count': 4, 'image_index': 0}
        html = ''.join(f'<img class="alignnone" src="https://cdn.example.com/{name}.png">'
                       for name in ['replacement', 'kids', 'striking', 'fishkill']).encode()
        self.assertEqual(monitor.resolve_url(source, lambda url: html),
                         'https://cdn.example.com/replacement.png')
        source['image_index'] = 3
        self.assertEqual(monitor.resolve_url(source, lambda url: html),
                         'https://cdn.example.com/fishkill.png')
        with self.assertRaises(ValueError):
            monitor.resolve_url(source, lambda url: html + b'<img class="alignnone" src="https://cdn.example.com/extra.png">')

    def test_unapproved_srcset_host_is_rejected(self):
        source = {'page': 'https://example.com/', 'image_path_pattern': r'\.png$'}
        with self.assertRaises(ValueError):
            monitor.resolve_url(source, lambda url: b'<img src="/schedule.png" srcset="https://other.example/schedule.png 2000w">')

    def test_metadata_does_not_trigger_change(self):
        image = Image.new('RGB', (100, 100), 'white')
        info = PngImagePlugin.PngInfo()
        info.add_text('comment', 'New export')
        self.assertFalse(monitor.compare(monitor.decode(png(image)), monitor.decode(png(image, info)))[0])

    def test_small_class_time_edit_is_detected(self):
        before = Image.new('RGB', (1536, 1024), 'white')
        after = before.copy()
        ImageDraw.Draw(after).text((100, 100), '6:30', fill='black')
        self.assertTrue(monitor.compare(before, after)[0])

    def test_minor_channel_noise_is_ignored(self):
        self.assertFalse(monitor.compare(Image.new('RGB', (100, 100), (250, 250, 250)), Image.new('RGB', (100, 100), (249, 249, 249)))[0])

    def test_resize_same_flat_content(self):
        self.assertFalse(monitor.compare(Image.new('RGB', (100, 100), 'white'), Image.new('RGB', (200, 200), 'white'))[0])

    def test_errors_do_not_skip_other_sources_or_replace_baselines(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data = png(Image.new('RGB', (100, 100), 'white'))
            for name in ['failed', 'unchanged', 'changed']:
                (root / (name + '.png')).write_bytes(data)
            sources = [{'id': name, 'name': name, 'url': name} for name in ['failed', 'unchanged', 'changed']]
            def fetch(url):
                if url == 'failed':
                    return b'<html>error page</html>'
                return data if url == 'unchanged' else png(Image.new('RGB', (100, 100), 'black'))
            report = monitor.check(sources, root, root / 'out', fetch)
            self.assertEqual([r['status'] for r in report['results']], ['error', 'unchanged', 'changed'])
            self.assertTrue(report['needs_review'])
            self.assertTrue((root / 'out/changed/diff.png').exists())
            self.assertEqual((root / 'changed.png').read_bytes(), data)


if __name__ == '__main__':
    unittest.main()
