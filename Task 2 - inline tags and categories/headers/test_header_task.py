"""Run python -m unittest test_header_task from this folder.

Set DARIJABOT_LIVE_TESTS=1 to also check current arywiki histories.
Live checks use the configured Pywikibot login and never save edits.
"""
import json
import os
import runpy
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pywikibot


class HeaderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.script = self.root / 'header_task.py'
        shutil.copyfile(Path(__file__).with_name(self.script.name), self.script)
        shutil.copyfile(Path(__file__).with_name('trusted_reviewers.txt'),
                        self.root / 'trusted_reviewers.txt')
        self.site = Mock()
        self.site.recentchanges.return_value = []
        self.pages = {}
        self.site.allpages.return_value = []
        self.site.simple_request.side_effect = self.request
        self.item = Mock()
        self.item.get.return_value = {'claims': {}}
        self.item.sitelinks = {}
        jobs = {key: dict(TAGCODE='{{' + key + '}}', ADD_SAVE_MESSAGE='add',
                          RMV_SAVE_MESSAGE='remove', TAG_EXCEPTION_CAT=['Exempt'],
                          SETFUNC='', GENERIC_FIX_ART_TAG_NAME='Issues',
                          RELATED_ARY_NAME_STR='sources')
                for key in ('NoSourceTag', 'NoCategoryTag', 'NoBacklinkTag',
                            'setNoOutLinkTag', 'NoPicturetag', 'BotArticleTag')}
        jobs['BotArticleTag']['TAGCODE'] = '{{مقال بوتي}}'
        self.page('ميدياويكي:عطاشة2.1.json').text = json.dumps({'JOBS': jobs})
        for target, value in [
            ('pywikibot.Site', self.site), ('pywikibot.Category', Mock()),
            ('pywikibot.ItemPage.fromPage', self.item),
            ('pywikibot.User', Mock(groups=lambda: [])),
            ('pywikibot.textlib.extract_templates_and_params', []),
            ('builtins.print', None)
        ]:
            self.mock(target, return_value=value)
        self.mock('pywikibot.Page', side_effect=lambda site, title: self.page(title))
        self.h = SimpleNamespace(**runpy.run_path(str(self.script)))
        self.p = self.page('Article')

    def mock(self, target, **kwargs):
        patcher = patch(target, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def request(self, **params):
        if params.get('prop') != 'revisions':
            raise AssertionError(params)
        rows = [dict(vars(r), timestamp=str(getattr(r, 'timestamp', pywikibot.Timestamp(2010, 8, 24))))
                for r in self.page(params['titles']).revisions(reverse=True)]
        request = Mock()
        request.submit.return_value = {'query': {'pages': [{'revisions': rows}]}}
        return request

    def page(self, title):
        if title not in self.pages:
            p = Mock(site=self.site, text='Body')
            p.title.return_value = title
            p.namespace.return_value = 0
            p.protection.return_value = {}
            p.isRedirectPage.return_value = False
            p.categories.return_value = []
            p.backlinks.return_value = []
            p.page_image.return_value = None
            p.revisions.return_value = [SimpleNamespace(
                user='Editor', revid=1, parentid=0, size=1200,
                timestamp=pywikibot.Timestamp(2010, 8, 24))]
            self.pages[title] = p
        return self.pages[title]

    def job(self, *titles, full=False):
        self.site.recentchanges.return_value = [{'title': t} for t in titles]
        if full:
            self.site.allpages.return_value = [self.page(t) for t in titles]
        with patch.object(sys, 'argv', ['header_task.py', 'login', '-all']
                          + ([] if full else ['-l'])):
            runpy.run_path(str(self.script), run_name='__main__')

    def test_validation(self):
        self.assertTrue(self.h.validate_page(self.p))
        for title in self.h.IGNORE_LIST + ['تصنيف:X']:
            self.assertFalse(self.h.validate_page(self.page(title)))
        for text in ('', self.h.DISAMB_TAG):
            self.p.text = text
            self.assertFalse(self.h.validate_page(self.p))
        self.p.isRedirectPage.side_effect = pywikibot.exceptions.NoPageError(self.p)
        self.assertFalse(self.h.validate_page(self.p))

    def toggle(self, setter, tag, body, resolve):
        tagged, summary = setter(self.p, body, '')
        self.assertEqual((tagged, summary), (tag + '\n' + body, 'add '))
        self.assertEqual(setter(self.p, tagged, ''), (tagged, ''))
        resolve()
        result, summary = setter(self.p, tagged, '')
        self.assertNotIn(tag, result)
        self.assertEqual(summary, 'remove ')

    def test_categories(self):
        cat = self.page('تصنيف:X')
        cat.categoryinfo = {'hidden': ''}
        self.p.categories.return_value = [cat]
        self.p.text = '[[تصنيف:X]]'
        self.toggle(self.h.setNoCategoryTag, self.h.NO_CATEGORY_TAG,
                    self.p.text, cat.categoryinfo.clear)

    def test_backlinks(self):
        links = [self.page('تصنيف:X')]
        self.p.backlinks.return_value = links
        self.toggle(self.h.setNoBacklinkTag, self.h.ORPHANED_PAGE_TAG,
                    'Body', lambda: links.append(self.page('Other')))

    def test_deadend(self):
        target = self.page('Target')
        target.text = ''
        self.toggle(self.h.setNoOutLinkTag, self.h.CUL_DE_SAC_TAG,
                    '[[Target#Heading|label]]', lambda: setattr(target, 'text', 'Body'))

    def test_invalid_outlinks(self):
        self.page('Category:X').namespace.return_value = 14
        loop = self.page('Loop')
        loop.isRedirectPage.return_value = True
        loop.getRedirectTarget.return_value = loop
        body = '[[Loop]] [[Category:X]] [[Article]] [[#Here]] <!--[[Other]]-->'
        result, _ = self.h.setNoOutLinkTag(self.p, body, '')
        self.assertIn(self.h.CUL_DE_SAC_TAG, result)
        loop.getRedirectTarget.return_value = self.page('Other')
        self.assertEqual(self.h.setNoOutLinkTag(self.p, result, ''), (body, 'remove '))

    def test_has_sources(self):
        for source in ('Some text <ref>Reference</ref>',
                       'Some text {{Sfn|Author|Year|p=Page}}',
                       'Some text {{sfn|Author|Year|p=Page}}',
                       '{{Sfn|Author}}', '{{sfn|Author|Year}}',
                       'Text with {{Sfn|Author}} and {{sfn|Author|Year}}'):
            with self.subTest(source=source):
                self.assertTrue(self.h.has_sources(source))
        self.assertFalse(self.h.has_sources('Some text without any source tags.'))

    def test_sources(self):
        self.toggle(self.h.setNoSourceTag, self.h.NO_SOURCES_ON_PAGE_TAG,
                    'Body', lambda: self.p.categories.return_value.append(self.page('Exempt')))
        pywikibot.textlib.extract_templates_and_params.return_value = [('Book', {})]
        self.page('Template:Book').get.return_value = '<ref>Source</ref>'
        self.assertTrue(self.h.find_template_sources('{{Book}}'))

    def test_ben_gurion(self):
        page = self.page('داڤيد بن-ڭوريون')
        page.page_image.return_value = 'David_Ben-Gurion_(D597-087).jpg'
        body = '{{معلومات شخص}}'
        self.assertEqual(self.h.setNoPicturetag(page, '{{مقالة ناقصينها تصاور|}}\n' + body, ''),
                         (body, 'remove '))
        pywikibot.ItemPage.fromPage.assert_not_called()

    def test_pictures(self):
        self.toggle(self.h.setNoPicturetag, '{{مقالة ناقصينها تصاور|Category:A_B}}',
                    '{{Commons category|A B}}', lambda: setattr(self.p.page_image, 'return_value', 'image'))
        for body in ('[[File:X.JPG]]', '<gallery>X.png</gallery>', 'Exempt', '{{Databox}}'):
            self.item.get.return_value = {'claims': {'P18': [1]}}
            self.assertEqual(self.h.setNoPicturetag(self.p, body + '{{Commons category|A}}', '')[1], '')

    def history(self, page, sizes):
        page.revisions.return_value = [
            SimpleNamespace(revid=i+1, parentid=i, size=size,
                            user='Editor' if i else 'DarijaBot')
            for i, size in enumerate(sizes)]

    def test_is_bot(self):
        self.assertTrue(self.h.is_bot('AmgharBot'))
        self.assertTrue(self.h.is_bot('BotFunast'))
        self.assertFalse(self.h.is_bot('Ideophagous'))
        pywikibot.User.return_value.groups = Mock(return_value=['bot'])
        self.assertTrue(self.h.is_bot('NewAccount'))

    def test_creator_uses_oldest_revision(self):
        self.history(self.p, [500, 510])
        self.assertTrue(self.h.is_created_by_bot(self.p))
        self.p.revisions.return_value.reverse()
        self.assertFalse(self.h.is_created_by_bot(self.p))

    def test_raw_and_filtered_contributions(self):
        for added, raw, filtered in [('x' * 1000, False, False),
                                     ('x' * 1001, True, True),
                                     ('<!--' + 'x' * 1001 + '-->', True, False)]:
            with self.subTest(raw=raw, filtered=filtered):
                self.history(self.p, [4, 4 + len(added)])
                self.p.getOldVersion.side_effect = {1: 'Body', 2: 'Body' + added}.__getitem__
                self.assertEqual(self.h.is_human_edits_sum_exceed_1000_bytes(self.p), raw)
                self.assertEqual(self.h.is_human_pure_text_sum_exceed_1000_bytes(self.p), filtered)
                self.assertEqual(self.h.isBotArticle(self.p), not filtered)

    def test_unreviewed_creation_months(self):
        months = 'يناير فبراير مارس أبريل ماي يونيو يوليوز غشت شتنبر أكتوبر نونبر دجنبر'
        for month, name in enumerate(months.split(), 1):
            with self.subTest(month=name):
                self.p.revisions.return_value[0].timestamp = pywikibot.Timestamp(2003, month, 22)
                result, summary = self.h.setUnreviewedTag(self.p, 'Body', 'prior ')
                self.assertEqual(result, '{{مقال مامراجعش|date=' + name + ' 2003}}\nBody')
                self.assertTrue(summary.startswith('prior '))
                self.assertEqual(self.h.setUnreviewedTag(self.p, result, ''), (result, ''))
        self.p.revisions.assert_called_with(reverse=True)

    def test_unreviewed_scope(self):
        for body in ('{{مقال مامراجعش}}', '{{ مقال_مامراجعش |date=ماي 2020}}'):
            updated, _ = self.h.setUnreviewedTag(self.p, body, '')
            self.assertIn('|date=غشت 2010', updated)
            self.assertEqual(self.h.setUnreviewedTag(self.p, updated, ''), (updated, ''))
        self.p.revisions.reset_mock()
        self.p.namespace.return_value = 1
        self.assertEqual(self.h.setUnreviewedTag(self.p, 'Body', ''), ('Body', ''))
        self.p.revisions.assert_not_called()

    def test_latest_untrusted_edit_date(self):
        history = self.p.revisions.return_value
        for month, user in [(6, 'Other'), (7, 'Editor'), (8, 'Tifratin'), (9, 'DarijaBot')]:
            history.append(SimpleNamespace(user=user, size=1200, parentid=len(history),
                                           revid=len(history)+1, timestamp=pywikibot.Timestamp(2025, month, 5)))
        tag = '{{مقال مامراجعش|date=يوليوز 2025}}'
        self.assertEqual(self.h.setUnreviewedTag(self.p, 'Body', '')[0], tag + '\nBody')
        old = '{{مقال مامراجعش|date=غشت 2010|extra=yes}}\nBody'
        updated, summary = self.h.setUnreviewedTag(self.p, old, '')
        self.assertEqual(updated, old.replace('غشت 2010', 'يوليوز 2025'))
        self.assertTrue(summary)
        self.assertEqual(self.h.setUnreviewedTag(self.p, updated, ''), (updated, ''))

    def test_remove_stale_aluminium_tag(self):
        page = self.page('ألومينيوم')
        page.revisions.return_value[0].user = 'Tifratin'
        body = '{{معلومات عنصر كيماوي}}\n<!-- {{مقال مامراجعش}} -->'
        text = '{{مقال مامراجعش|date=أكتوبر 2020}}\n' + body
        result, summary = self.h.setUnreviewedTag(page, text, 'prior ')
        self.assertEqual(result, body)
        self.assertIn('مامراجعش', summary)
        self.assertEqual(self.h.setUnreviewedTag(page, result, ''), (body, ''))

    def test_remove_stale_jp_tag(self):
        page = self.page('.jp')
        page.revisions.return_value[0].timestamp = pywikibot.Timestamp(2022, 11, 1)
        pywikibot.User.side_effect = lambda site, name: Mock(
            groups=lambda: ['sysop'] if name == 'Ideophagous' else [])
        history = page.revisions.return_value
        text = '{{مقال مامراجعش|date=نونبر 2022}}\nBody'
        for i in range(5):
            history.append(SimpleNamespace(user='Ideophagous', revid=i+2, parentid=i+1,
                                           size=1201+i))
            result, _ = self.h.setUnreviewedTag(page, text, '')
            self.assertEqual(result, text if i < 4 else 'Body')

    def test_unreviewed_creator_exemption(self):
        pywikibot.User.side_effect = lambda site, name: Mock(groups=lambda: [name])
        for group in ('sysop', 'patroller', 'autopatrolled'):
            with self.subTest(group=group):
                self.p.revisions.return_value[0].user = group
                result = self.h.setUnreviewedTag(self.p, 'Body', 'prior ')
                if group == 'autopatrolled':
                    self.assertIn('{{مقال مامراجعش|', result[0])
                else:
                    self.assertEqual(result, ('Body', 'prior '))

    def test_additional_trusted_reviewer(self):
        history = self.p.revisions.return_value
        history[0].user = 'Tifratin'
        self.assertEqual(self.h.setUnreviewedTag(self.p, 'Body', ''), ('Body', ''))
        self.assertFalse(self.h.is_bot('Tifratin'))
        history[0].user = 'Newcomer'
        history.append(SimpleNamespace(user='Tifratin', revid=2, parentid=1, size=800))
        self.assertEqual(self.h.setUnreviewedTag(self.p, 'Body', ''), ('Body', ''))

    def test_manual_reviewer_list(self):
        (self.root / 'trusted_reviewers.txt').write_text(
            '# comment\n\n  Another_Editor  \n', encoding='utf-8')
        self.assertEqual(self.h.load_trusted_reviewers(), {'Another Editor'})

    def test_unreviewed_absolute_deltas(self):
        groups = {'Editor': ['sysop'], 'Patrol': ['patroller'], 'Auto': ['autopatrolled']}
        pywikibot.User.side_effect = lambda site, name: Mock(groups=lambda: groups.get(name, []))
        history = self.p.revisions.return_value
        history[0].user = 'Newcomer'
        # Creation and the autopatrolled user's 900 bytes don't count.
        for user, size in [('Auto', 2100), ('Editor', 2400), ('Patrol', 2201)]:
            history.append(SimpleNamespace(user=user, size=size, parentid=len(history),
                                           revid=len(history) + 1))
        self.assertIn('{{مقال مامراجعش|', self.h.setUnreviewedTag(self.p, 'Body', '')[0])
        for size in (2200, 1800):
            history[-1].size = size
            self.assertEqual(self.h.setUnreviewedTag(self.p, 'Body', ''), ('Body', ''))

    def test_unreviewed_percentage_of_latest_size(self):
        pywikibot.User.side_effect = lambda site, name: Mock(
            groups=lambda: ['patroller'] if name == 'Reviewer' else [])
        history = self.p.revisions.return_value
        history[0].size = 600
        # +200 and -100 by a patroller, followed by ordinary article growth.
        for user, size in [('Reviewer', 800), ('Reviewer', 700), ('Other', 1000)]:
            history.append(SimpleNamespace(user=user, size=size, parentid=len(history),
                                           revid=len(history) + 1))
        for size in (999, 1000, 1001):
            with self.subTest(size=size):
                history[-1].size = size
                result = self.h.setUnreviewedTag(self.p, 'Body', 'prior')
                if size == 999:
                    self.assertEqual(result, ('Body', 'prior'))
                else:
                    self.assertIn('{{مقال مامراجعش|', result[0])

    def test_ben_gurion_review_edits(self):
        pywikibot.User.side_effect = lambda site, name: Mock(
            groups=lambda: ['sysop', 'patroller'] if name == 'Ideophagous' else [])
        history = self.p.revisions.return_value
        history[0].size = 3564
        for user, sizes in [
                ('Author', [3548, 5579, 5601, 5495]),
                ('DarijaBot', [5537]), ('MenoBot', [5538]),
                ('AltHorizon', [5694, 5709]),
                ('Ideophagous', [5709, 5715, 5713, 5734, 5775, 5771]),
                ('DarijaBot', [5815, 5822])]:
            for size in sizes:
                history.append(SimpleNamespace(user=user, size=size, parentid=len(history),
                                               revid=len(history) + 1))
        self.assertEqual(self.h.setUnreviewedTag(self.p, 'Body', 'prior'), ('Body', 'prior'))

    def test_review_count_boundaries(self):
        pywikibot.User.side_effect = lambda site, name: Mock(
            groups=lambda: ['patroller'] if name == 'Reviewer' else [])
        history = self.p.revisions.return_value
        history[0].size = 80

        def edit(user, delta):
            history.append(SimpleNamespace(user=user, size=history[-1].size + delta,
                                           parentid=len(history), revid=len(history) + 1))

        def tagged():
            return '{{مقال مامراجعش|' in self.h.setUnreviewedTag(self.p, 'Body', '')[0]

        for _ in range(4):
            edit('Reviewer', 1)
        self.assertTrue(tagged())
        edit('Tifratin', 0)
        self.assertFalse(tagged())
        existing = '{{مقال مامراجعش|date=غشت 2010}}\nBody'
        self.assertEqual(self.h.setUnreviewedTag(self.p, existing, '')[0], 'Body')
        edit('Author', 500)
        self.assertFalse(tagged())
        edit('Author', 501)
        self.assertTrue(tagged())
        for _ in range(5):
            edit('Tifratin', -1)
        self.assertFalse(tagged())

    def test_1960_retag(self):
        page = self.page('عوام 1960')
        self.history(page, [861, 1010, 988])
        self.assertFalse(self.h.is_human_edits_sum_exceed_1000_bytes(page))
        self.assertEqual(self.h.setBotArticleTag(page, 'Body', ''),
                         ('{{مقال بوتي}}\nBody', 'add '))
        self.assertEqual(self.h.setBotArticleTag(self.p, '{{مقال بوتي}}\nBody', ''),
                         ('Body', 'remove '))

    def test_bot_tag_blocks_unreviewed(self):
        for tag in ('{{مقال بوتي}}', '{{ مقال_بوتي }}'):
            self.assertEqual(self.h.setUnreviewedTag(self.p, tag, 'prior'), (tag, 'prior'))
        self.p.revisions.assert_not_called()

    def test_bot_replaces_unreviewed(self):
        self.history(self.p, [861, 1010, 988])
        bot = '{{مقال بوتي}}\n'
        body = 'Body\n<!-- {{مقال مامراجعش}} -->'
        for header in ('{{مقال مامراجعش|date=غشت 2023}}\n',
                       bot + '{{ مقال_مامراجعش }}\n', '{{مقال مامراجعش}}\n' + bot):
            with self.subTest(header=header):
                result, summary = self.h.setBotArticleTag(self.p, header + body, '')
                self.assertEqual(result, bot + body)
                self.assertIn('مامراجعش', summary)
                self.assertEqual(self.h.setUnreviewedTag(self.p, result, summary), (result, summary))
                self.assertEqual(self.h.setBotArticleTag(self.p, result, ''), (result, ''))

    def test_utf8_threshold(self):
        for count in (500, 501):
            self.history(self.p, [10, 10 + count * 2])
            self.p.getOldVersion.side_effect = {1: '', 2: 'ع' * count}.__getitem__
            self.assertEqual(self.h.isBotArticle(self.p), count == 500)

    def test_full_cycle(self):
        self.job('Article', full=True)
        self.assertEqual(Path(self.h.ARTICLE_CURSOR).read_text(), '')
        self.job('Article', full=True)
        self.assertEqual(self.p.protection.call_count, 2)
        self.assertIsNone(self.h.get_last_run_datetime())
        self.assertFalse((self.root / 'recent_log.txt').exists())

    def test_hourly(self):
        (self.root / 'recent_log.txt').write_text('Article\n')
        self.site.allpages.return_value = [self.p, self.page('Old')]
        self.job('Article', 'Article')
        self.assertIn('{{مقال مامراجعش|date=غشت 2010}}', self.p.text)
        self.p.save.assert_called_once()
        self.page('Old').save.assert_called_once()
        query = self.site.recentchanges.call_args.kwargs
        self.assertEqual((query['end'] - query['start']).total_seconds(), 86400)
        checkpoint = self.h.get_last_run_datetime()
        self.assertEqual(checkpoint, query['end'].replace(microsecond=0))
        self.job()
        self.assertEqual(self.site.recentchanges.call_args.kwargs['start'], checkpoint)

    def test_weekly_user_log(self):
        pywikibot.User.return_value.groups = Mock(return_value=[])
        with patch('time.time', return_value=1000) as clock:
            self.job('First')
            clock.return_value += 7 * 86400 - 1
            self.job('Next')
            pywikibot.User.return_value.groups.assert_called_once()
            clock.return_value += 1
            pywikibot.User.return_value.groups.return_value = ['patroller']
            self.job('Third')
            self.assertEqual(pywikibot.User.return_value.groups.call_count, 2)
            self.assertNotIn('{{مقال مامراجعش', self.page('Third').text)
            self.job('Fourth')
            self.assertEqual(pywikibot.User.return_value.groups.call_count, 2)
            self.assertNotIn('{{مقال مامراجعش', self.page('Fourth').text)

    def test_resume_after_interruption(self):
        second = self.page('Second')
        second.revisions.side_effect = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.job('First', 'Second', full=True)
        cursor = Path(self.h.ARTICLE_CURSOR)
        self.assertEqual(cursor.read_text(), 'First')
        second.revisions.side_effect = None
        self.site.allpages.return_value = [self.page('First'), second]
        self.job()
        self.site.allpages.assert_called_with(start='First', namespace=0, filterredir=False)
        self.page('First').protection.assert_called_once()
        second.save.assert_called_once()
        self.assertEqual(cursor.read_text(), '')

    def test_resume_after_deleted_title(self):
        self.h.write_article_cursor('عوام 1960')
        self.job('عوام 1970', full=True)
        self.site.allpages.assert_called_with(start='عوام 1960', namespace=0, filterredir=False)
        self.page('عوام 1970').save.assert_called_once()

    def test_budget_and_retry(self):
        first = self.page('First')
        second = self.page('Second')
        self.site.allpages.return_value = [first, second]
        with patch('time.monotonic', return_value=0) as clock:
            def failed(summary):
                clock.return_value = 99999
                raise RuntimeError('failed')
            first.save.side_effect = failed
            self.job()
        self.assertEqual(self.h.load_failed_saves(), {'First'})
        self.assertEqual(Path(self.h.ARTICLE_CURSOR).read_text(), 'First')
        second.protection.assert_not_called()
        first.save.side_effect = None
        first.text = 'Body'
        self.job()
        self.assertFalse(self.h.load_failed_saves())
        self.assertEqual(first.save.call_count, 2)
        second.save.assert_called_once()

    def test_protected_pages(self):
        self.h.write_failed_saves({'Article'})
        self.p.protection.return_value = {'edit': ('autoconfirmed', 'infinity')}
        late = self.page('Late')
        late.save.side_effect = pywikibot.exceptions.LockedPageError(late)
        self.page('Next').protection.return_value = {'move': ('sysop', 'infinity')}
        self.job('Late', 'Next')
        self.p.save.assert_not_called()
        self.page('Next').save.assert_called_once()
        self.assertFalse(self.h.load_failed_saves())

    def test_processing_failure_is_retried(self):
        self.p.revisions.side_effect = RuntimeError('temporary')
        self.job('Article', 'Next')
        self.page('Next').save.assert_called_once()
        self.assertEqual(self.h.load_failed_saves(), {'Article'})
        self.p.revisions.side_effect = None
        self.job()
        self.p.save.assert_called_once()
        self.assertFalse(self.h.load_failed_saves())

    def test_partial_checkpoint(self):
        def changes(**kwargs):
            for i in range(25):
                yield {'title': 'Article', 'timestamp': '2025-01-02T03:04:05Z'}
            raise RuntimeError('feed interrupted')
        self.site.recentchanges.side_effect = changes
        with self.assertRaisesRegex(RuntimeError, 'feed interrupted'):
            self.job()
        self.assertEqual(Path(self.h.LAST_RUN_FILE).read_text(), '2025-01-02 03:04:05')

    def test_revision_pagination(self):
        def batch(i):
            row = dict(revid=i, parentid=i-1, user='Editor', size=100*i,
                       timestamp='2010-08-24T00:00:00Z')
            return {'query': {'pages': [{'revisions': [row]}]}}
        first = batch(1)
        first['continue'] = {'rvcontinue': 'next', 'continue': '||'}
        self.site.simple_request.side_effect = None
        self.site.simple_request.return_value.submit.side_effect = [first, batch(2)]
        stream = self.h.revision_metadata(self.p)
        self.assertEqual(next(stream).revid, 1)
        self.site.simple_request.assert_called_once()
        self.assertEqual(next(stream).revid, 2)
        self.assertEqual(self.site.simple_request.call_args.kwargs['rvcontinue'], 'next')

    def test_weekly_diagnostics(self):
        self.h.print_to_console_and_log('progress')
        start = 1000
        self.h.purge_diagnostics(start)
        self.h.purge_diagnostics(start + 1)
        self.assertIn('progress', Path(self.h.LOCAL_LOG).read_text())
        self.h.purge_diagnostics(start + 7 * 86400)
        self.assertEqual(Path(self.h.LOCAL_LOG).read_text(), '')

    def test_stream_recent_changes(self):
        def changes(**kwargs):
            yield {'title': 'Article'}
            self.p.save.assert_called_once()
            yield {'title': 'Next'}
        self.site.recentchanges.side_effect = changes
        self.job()
        self.page('Next').save.assert_called_once()

    def test_checkpoint_formats(self):
        path = Path(self.h.LAST_RUN_FILE)
        path.write_text('')
        self.assertIsNone(self.h.get_last_run_datetime())
        path.write_text('2026-01-02 03:04')
        self.assertEqual(self.h.get_last_run_datetime().minute, 4)
        path.write_text('broken')
        with self.assertRaises(ValueError):
            self.h.get_last_run_datetime()

    def test_retry_and_continue(self):
        self.p.save.side_effect = RuntimeError('failed')
        self.job('Article', 'Next')
        self.page('Next').save.assert_called_once()
        self.assertEqual(self.h.load_failed_saves(), {'Article'})
        self.p.text = 'Body'
        self.p.save.side_effect = None
        self.job()
        self.assertEqual(self.p.save.call_count, 2)
        self.assertFalse(self.h.load_failed_saves())

    def test_success_breaks_failure_streak(self):
        for name in 'ABD':
            self.page(name).save.side_effect = RuntimeError('failed')
        self.job(*'ABCD')
        self.assertEqual(self.h.load_failed_saves(), set('ABD'))

    def test_no_change_clears_retry(self):
        self.h.write_failed_saves({'Article'})
        self.job()
        self.p.save.reset_mock()
        self.h.write_failed_saves({'Article'})
        self.job()
        self.p.save.assert_not_called()
        self.assertFalse(self.h.load_failed_saves())

    def test_infobox_and_foreign_image(self):
        self.item.get.return_value = {'claims': {'P18': [1]}}
        self.item.sitelinks = {'enwiki': '[[Example]]'}
        self.page('Example').text = '[[File:X.jpg]]'
        self.page('موضيل:معلومات شخص').text = 'P18'
        self.assertEqual(self.h.setNoPicturetag(self.p, '{{معلومات شخص}}', '')[1], '')
        self.assertEqual(self.h.setNoPicturetag(self.p, 'Body', '')[1], 'add ')

    def test_extra_tag_helpers(self):
        body, _ = self.h.setEmptyParagraphTag(self.p, '== Title ==\n', '')
        self.assertIn(self.h.EMPTY_PARAGRAPH_TAG, body)
        tags = [self.h.NO_SOURCES_ON_PAGE_TAG, self.h.CUL_DE_SAC_TAG,
                self.h.ORPHANED_PAGE_TAG]
        body, _ = self.h.add_smth_not_right_tag(self.p, ''.join(tags), '')
        self.assertIn('|problems=', body)
        self.assertFalse(self.h.get_problems(body))

    def test_consecutive_alert(self):
        for name in 'ABC':
            self.page(name).save.side_effect = RuntimeError('failed')
        with self.assertRaisesRegex(RuntimeError, '3 consecutive'):
            self.job(*'ABCD')
        self.page('D').save.assert_called_once()
        self.assertEqual(self.h.load_failed_saves(), set('ABC'))
        self.assertIsNotNone(self.h.get_last_run_datetime())


@unittest.skipUnless(os.environ.get('DARIJABOT_LIVE_TESTS') == '1',
                     'Set DARIJABOT_LIVE_TESTS=1 for live arywiki checks')
class LiveBotArticleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        site = pywikibot.Site('ary', 'wikipedia')
        with patch.object(pywikibot, 'Site', return_value=site):
            cls.h = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name('header_task.py'))))

    def check_pages(self, predicate, cases):
        for title, expected in cases.items():
            with self.subTest(title=title):
                self.assertEqual(predicate(pywikibot.Page(self.h.site, title)), expected)

    def test_is_bot(self):
        for user, expected in [('AmgharBot', True), ('BotFunast', True), ('Ideophagous', False)]:
            with self.subTest(user=user):
                self.assertEqual(self.h.is_bot(user), expected)

    def test_is_created_by_bot(self):
        self.check_pages(self.h.is_created_by_bot,
                         {'أبادو (أيت سعدلي لوطا)': True, 'سنوريات الشكل': False})

    def test_human_edits(self):
        self.check_pages(self.h.is_human_edits_sum_exceed_1000_bytes,
                         {'عوام 2000': True, 'عوام 1930': True})

    def test_human_pure_text(self):
        self.check_pages(self.h.is_human_pure_text_sum_exceed_1000_bytes,
                         {'عوام 2000': True, 'عوام 1930': False})

    def test_bot_article(self):
        self.check_pages(self.h.isBotArticle, {
            'عوام 1930': True, 'عوام 1960': True, 'عوام 2010': False,
            'شمال إفريقيا و الشرق لأوسط': False,
        })


if __name__ == '__main__':
    unittest.main()
