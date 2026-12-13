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
        self.site = Mock()
        self.site.recentchanges.return_value = []
        self.pages = {}
        self.submit = self.site.simple_request.return_value.submit
        self.submit.return_value = {'query': {'categorymembers': []}}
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

    def page(self, title):
        if title not in self.pages:
            p = Mock(site=self.site, text='Body')
            p.title.return_value = title
            p.namespace.return_value = 0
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
            self.assertEqual(self.h.setUnreviewedTag(self.p, body, ''), (body, ''))
        self.p.namespace.return_value = 1
        self.assertEqual(self.h.setUnreviewedTag(self.p, 'Body', ''), ('Body', ''))
        self.p.revisions.assert_not_called()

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

    def test_weekly_full_run(self):
        self.job('Article', full=True)
        self.job('Article', full=True)
        self.p.save.assert_called_once()
        self.assertIsNone(self.h.get_last_run_datetime())
        self.assertFalse(self.h.reset_recent_log_if_due(0))
        Path(self.h.RECENT_LOG_RESET_FILE).write_text('0')
        self.assertTrue(self.h.reset_recent_log_if_due(7 * 86400))
        self.assertEqual(self.h.load_pages_in_log(), [])

    def test_hourly(self):
        Path(self.h.RECENT_LOG_FILE).write_text('Article\n')
        self.submit.return_value = {'query': {'categorymembers': [{'title': 'Old'}]}}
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
        self.submit.assert_called_once()
        self.h.write_bot_article_recheck_time(100)
        self.assertTrue(self.h.bot_article_recheck_is_due(100 + 7 * 86400))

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

    def test_multiple_batches(self):
        self.submit.side_effect = [
            {'query': {'categorymembers': [{'title': 'First'}]},
             'continue': {'continue': '-||', 'cmcontinue': 'page2'}},
            {'query': {'categorymembers': [{'title': 'Second'}]}},
        ]
        self.job()
        self.page('First').save.assert_called_once()
        self.page('Second').save.assert_called_once()
        self.assertFalse(self.h.bot_article_recheck_is_due())

    def test_resume_category_after_interruption(self):
        cursor = {'continue': '-||', 'cmcontinue': 'page2'}
        self.submit.return_value = {'query': {'categorymembers': [{'title': 'First'}]},
                                    'continue': cursor}
        with patch('time.monotonic', return_value=0) as clock:
            self.page('First').save.side_effect = lambda summary: setattr(clock, 'return_value', 99999)
            self.job()
        self.assertEqual(self.site.simple_request.call_args.kwargs['cmlimit'], 100)
        self.assertTrue(self.h.bot_article_recheck_is_due())
        self.submit.return_value = {'query': {'categorymembers': [{'title': 'Second'}]}}
        second = self.page('Second')
        second.revisions.side_effect = RuntimeError('interrupted')
        with self.assertRaisesRegex(RuntimeError, 'interrupted'):
            self.job()
        self.assertIsNotNone(self.h.get_last_run_datetime())
        second.revisions.side_effect = None
        self.job()
        self.assertEqual(self.site.simple_request.call_args.kwargs['cmcontinue'], 'page2')
        self.assertFalse(self.h.bot_article_recheck_is_due())
        second.save.assert_called_once()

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
