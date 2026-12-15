"""Evidence-first behavior layers for the full archive, not attention tracking."""
import re
from itertools import islice

SCHEMA = 'lifelog.behavior-evidence.v1'
LIMIT = 262144
APPLICATIONS = {
    'dia': 'browser', 'safari': 'browser', 'google chrome': 'browser',
    'firefox': 'browser', '微信': 'communication', 'messages': 'communication',
    '信息': 'communication', 'metatrader 5': 'market_terminal', 'metatrader': 'market_terminal',
    'tradingview': 'market_terminal', '预览': 'document_viewer', 'preview': 'document_viewer',
}
RAW = {'article': 'article_text', 'web': 'browser_sample', 'share': 'shared_text',
       'note': 'personal_record_text', 'image': 'image_object', 'voice': 'audio_object',
       'open': 'foreground_edge', 'close': 'foreground_edge', 'notify': 'notification_text'}
EXPRESSION = re.compile(r'(?:\A|(?<=[。！？!?\n]))[^\S\n]*(我(?:打算|计划|决定|准备|不打算))[^。！？!?\n]{1,160}[。！？!?]?')


def build(doc,media_evidence):
    records = {}
    media = media_evidence['records']
    for i,event in enumerate(doc['events']):
        ident = event['id']; kind = event['kind']; app = event.get('app') or ''
        ptr = f'/events/{i}'
        raw = RAW.get(kind,'record')
        text_ref = (ptr+'/body' if event.get('body') and kind not in ('open','close') else None)
        resolution = 'source_text' if text_ref else None
        if ident in media:
            text_ref = media[ident]['extraction']['complete_text']
            resolution = 'automatically_recognized_text' if text_ref else None
        function = APPLICATIONS.get(app.casefold())
        # Only direct first-person expression in a saved note is a cue, not
        # independently authenticated intent. Audio speaker identity is unknown.
        expressed = []
        if kind=='note' and text_ref:
            probe = event['body'][:LIMIT]
            expressed = [{'pointer':text_ref,'span':list(match.span()),
                          'status':'first_person_text_unverified'}
                         for match in islice(EXPRESSION.finditer(probe),16)
                         if match.end()<len(probe) or len(probe)==len(event['body'])]
        records[ident] = {
            'observed': {'pointer':ptr,'kind':raw,'recorded_time_ms':event['at'],
                         'time_origin':event.get('origin'),'time_precision':event.get('precision')},
            'application_function': {'candidate':function,'basis':ptr+'/app' if function else None,
                                     'classification':'exact_app_name_catalog' if function else 'unknown'},
            'content': {'text':text_ref,'status':resolution or 'unknown'},
            'possible_purpose': {'state':'unknown','candidates':[]},
            'stated_intent': {'verified':False,'first_person_source_quotes':expressed},
            'ai_inference': {'state':'not_run','items':[]},
        }
    trade = [{'pointer':f'/trading/sources/{i}', 'deals':f'/trading/sources/{i}/deals',
              'kind':'observed_trade_import','purpose':'unknown','intent':'unknown'}
             for i,_ in enumerate(doc['trading']['sources'])]
    return {'schema':SCHEMA,'records':records,'trading_sources':trade,
            'limitations':'App function is a catalog cue, not activity purpose. Foreground time is not attention. Neither inferred intent nor broker causation is supplied.',
            'span_unit':'unicode_code_point'}
