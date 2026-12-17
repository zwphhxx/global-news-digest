from unittest import TestCase
from backend.major_public_layout import read_public_layout

ABS='https://www.abs.gov.au/media-centre/media-releases/unemployment-rate-falls-48'
ABC='https://www.abc.net.au/news/2026-12-17/unemployment-rate-australia-november-2026/107510572'
TEXT='This independent public article contains a clearly bounded normal paragraph for the extraction fixture. '*6
STAMP='2026-12-17T00:30:00+00:00'

class TestPublicArticle(TestCase):
    def ready(self,url,page):
        return read_public_layout(url,page,date_reader=lambda _r:STAMP)

    def test_abs_printed_time_and_body_scope(self):
        before='<div class="field--name-field-abs-release-date">Release date and time<div>17/12/2026 11:30am AEDT</div></div>'
        body='<div class="abs-content field--name-field-abs-text-paragraph-content"><p>'+TEXT+'</p></div>'
        self.assertEqual(self.ready(ABS,before+body),(TEXT.strip(),STAMP))
        self.assertIsNone(self.ready(ABS,body))
        self.assertIsNone(self.ready(ABS,before+body.replace('<p>','<table></table><p>')))

    def test_abc_article_only_no_cards_or_paywalls(self):
        page='<main><article><p>'+TEXT+'</p><article data-component="GenericCard"><p>noise</p></article></article></main>'
        self.assertEqual(self.ready(ABC,page),(TEXT.strip(),STAMP))
        self.assertIsNone(self.ready(ABC,page+page))
        self.assertIsNone(self.ready(ABC,page.replace('<p>','<p class="paywall">',1)))
        self.assertIsNone(self.ready(ABC,page.replace('<article>','<article id="unsupported">')))
