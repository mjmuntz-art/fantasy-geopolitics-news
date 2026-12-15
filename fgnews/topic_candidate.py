"""Topic screening: frozen transparent rule (T-RULE) and one fitted TF-IDF model (T-ML).

Lexicons were fixed before the first experimental run (see PREREGISTRATION.md). Every decision
returns the matched terms so a student or teacher can see why an article counted.
"""
from __future__ import annotations
import re
from urllib.parse import urlsplit

EXCLUDE_PATH = re.compile(r'(?:^|[/_.-])(sports?|nfl|nba|mlb|nhl|ncaa|soccer|football|cricket|golf|tennis|entertainment|celebrit(?:y|ies)|showbiz|tv|music|movies?|film|lifestyle|life-style|food|recipes?|travel|style|fashion|beauty|shopping|deals|horoscopes?|astrology|games?|gaming|puzzles|crossword|press-releases?|globe-newswire|business-wire|prnewswire|sponsored|advertorial|homes-for-sale|real-estate)(?=$|[/_.-])', re.I)
EXCLUDE_TITLE = re.compile(r"\b(recipe|horoscope|tour dates|album|trailer|box office|season finale|episode \d|nfl|nba|mlb|nhl|touchdown|quarterback|playoffs?|giveaway|red carpet|homes for sale|patch notes|review:|deal of the day|best .* deals|how to|tips for)\b", re.I)
PUBLIC_AFFAIRS = re.compile(r"\b(elect\w*|vot(?:e|es|ers|ing)|ballot|referendum|campaign\w*|government\w*|governor\w*|mayor\w*|council|parliament\w*|congress\w*|senat\w*|assembl(?:y|ies)|legislat\w*|lawmakers?|bill\b|law\b|laws\b|policy|policies|regulat\w*|minister\w*|ministry|president\w*|prime minister|cabinet|diplomat\w*|embass\w*|ambassador|sanction\w*|tariff\w*|treaty|summit|court\w*|judge|ruling|prosecut\w*|supreme court|constitution\w*|budget\w*|shutdown|fund(?:ing)?\b|tax(?:es|ation)?\b|deficit|debt\b|econom\w*|inflation|interest rates?|central bank|federal reserve|gdp|recession|unemployment|jobs report|trade\b|exports?|imports?|currency|investment\w*|stocks?\b|markets?\b|housing market|strike\b|union\b|protest\w*|war\b|ceasefire|military|troops|missile\w*|drone strikes?|conflict|invasion|attack\w*|terror\w*|refugees?|migra\w*|deport\w*|asylum|humanitarian|earthquake|hurricane|flood\w*|wildfire\w*|storm\b|outbreak|epidemic|pandemic|vaccin\w*|public health|national security|corruption|infrastructure|power outage|blackout)\b", re.I)


def url_tokens(url: str) -> str:
    parts = urlsplit(url or '')
    return ' '.join(t for t in re.split(r'[/_.\-?=&]+', parts.path) if t and not t.isdigit())


def t_rule(title: str, url: str, text: str) -> dict:
    path = urlsplit(url or '').path
    ex = EXCLUDE_PATH.search(path) or EXCLUDE_TITLE.search(title or '')
    if ex:
        return {'topic': 'no', 'basis': 'exclusion', 'evidence': ex.group(0).strip('/_.-')}
    lead = (title or '') + ' \n ' + (text or '')[:600]
    hits = sorted({m.group(0).lower() for m in PUBLIC_AFFAIRS.finditer(lead)})
    if hits:
        return {'topic': 'yes', 'basis': 'public_affairs_terms', 'evidence': '|'.join(hits[:8])}
    return {'topic': 'no', 'basis': 'no_public_affairs_terms', 'evidence': ''}


def ml_document(title: str, url: str, text: str) -> str:
    return f"{title or ''} {url_tokens(url)} {(text or '')[:1500]}"


def make_model():
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    return make_pipeline(TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=2, lowercase=True),
                         LogisticRegression(C=1.0, class_weight='balanced', max_iter=2000))
