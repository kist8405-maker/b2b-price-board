#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
쌀수록(ssalsurok.com) 정적 SEO 카탈로그 생성기
================================================

하는 일
  1. Supabase 공개 뷰(quotes_public) · 공개 상품 정보(products: id, cat, name, unit, specs)만
     anon 공개 키로 읽어 온다. (관리자 테이블·실제 상호·연락처는 절대 읽지 않는다)
  2. 구매자 화면 기본 모드와 같은 계산으로 품목별
     · 최저 공급가(택배비 제외)와 대표 견적의 익명 공급사 코드
     · 배송 조건(무료배송 / + 택배비 N원 / 택배비 별도)
     · 비교 수(공급사 수) · 규격
     를 뽑는다.
  3. 정적 페이지를 만든다.
     · catalog/index.html        — 카테고리 안내 + 대표 품목 100선 + 안내/FAQ
     · catalog/{slug}.html        — 카테고리별 전체 품목 단가표(10개)
  4. index.html 에 정적 SEO 보강을 넣는다. (마커 블록이라 다시 실행해도 안전)
     · 초기 HTML 숫자(공급사 32곳 · 2,549개 품목 · 2,847개 실단가 견적 …)
     · <section id="seoStatic"> 정적 요약 표(JS 가 켜지면 즉시 숨겨 기존 UI 는 그대로)
     · JSON-LD (WebSite + Organization + ItemList)
  5. sitemap.xml 을 / · /catalog/ · 카테고리 10개 · /join/ · /privacy/ 로 갱신하고,
     rss.xml (RSS 2.0) 을 / · /catalog/ · 카테고리 10개 · /join/ 로 갱신한다.
  6. 만든 결과물 전체를 익명성·비밀정보 금지어로 자가 검사한다. (0건이 아니면 실패)

실행
  python3 scripts/generate_seo_catalog.py
"""
from __future__ import annotations

import argparse
import datetime
import email.utils
import html
import json
import math
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

SITE = "https://ssalsurok.com"
KST = datetime.timezone(datetime.timedelta(hours=9))

# 홈 meta description / og:description — 네이버 서치어드바이저 '페이지 설명' 80자 이내 권장(55~72자)에 맞춘 값
HOME_DESC = '가격의 마침표, 쌀수록. B2B 식자재·공구·위탁 셀러를 위한 단가 비교 플랫폼 — 공급가와 수량별 택배비 한눈에 비교.'
META_DESC_MAX = 80

# 홈 OG / Twitter 미리보기 설명 — 매 실행마다 최신 집계(stats)로 갱신한다 (80자 이내 유지)
def home_og_desc(st):
    return ('공급사 %d곳 · %s개 품목 · %s개 실단가 견적(비교 %s개) — B2B 식자재 공급가·택배비 한눈에 무료 비교.'
            % (st['suppliers'], by(st['items']), by(st['quotes']), by(st['comparable'])))

# RSS 2.0 (/rss.xml) — 네이버 서치어드바이저·검색 노출용
RSS_URL = SITE + '/rss.xml'
RSS_TITLE = '쌀수록 | B2B 식자재 단가 비교'
RSS_DESC = HOME_DESC
RSS_LANGUAGE = 'ko'
JOIN_LASTMOD = '2026-12-22'
PRIVACY_LASTMOD = '2026-12-23'
JOIN_TITLE = '무료 입점 신청 | 쌀수록. B2B 식자재 단가 비교'
JOIN_DESC = '제조사·공급사 무료 입점 — 단가표 접수, 입점비·중개수수료 0원, 상호 비공개(익명 코드), 거래처 직입금.'

CAT_ORDER = ['쌀·곡물', '육류', '수산물', '채소', '과일', '소스·장류', '가공·간편식', '김치·반찬', '유제품', '음료']
CAT_SLUG = {
    '쌀·곡물': 'rice-grain', '육류': 'meat', '수산물': 'seafood', '채소': 'vegetables', '과일': 'fruits',
    '소스·장류': 'sauce-paste', '가공·간편식': 'processed-food', '김치·반찬': 'kimchi-side',
    '유제품': 'dairy', '음료': 'beverage',
}
CAT_EMOJI = {
    '수산물': '🐟', '채소': '🥬', '육류': '🥩', '가공·간편식': '🍱', '김치·반찬': '🥘',
    '과일': '🍎', '소스·장류': '🧂', '쌀·곡물': '🌾', '유제품': '🥛', '음료': '🥤',
}
CAT_INTRO = {
    '쌀·곡물': '쌀·곡물류의 도매 공급가를 품목·규격별로 정리했습니다. 포장 단위와 최저 공급가, 배송 조건을 나란히 확인하세요.',
    '육류': '삼겹살·목살·닭고기 등 육류 식자재의 B2B 공급가를 품목·규격별로 정리했습니다. 냉장·냉동 구분과 원산지, 배송 조건을 함께 비교하세요.',
    '수산물': '생선·갑각류·조개류·건어물 등 수산물 식자재의 공급가를 품목별로 정리했습니다. 규격·원산지·보관 방식과 최저 공급가를 함께 확인하세요.',
    '채소': '채소류 식자재의 도매 공급가를 품목·규격별로 정리했습니다. 박스·팩 단위 규격과 배송 조건을 함께 비교해 보세요.',
    '과일': '과일류 식자재의 B2B 공급가를 품목·규격별로 정리했습니다. 원산지·당도·포장 단위와 최저 공급가를 함께 확인하세요.',
    '소스·장류': '소스·장류 식자재의 공급가를 품목·규격별로 정리했습니다. 대용량 포장 단위와 배송 조건을 함께 비교하세요.',
    '가공·간편식': '밀키트·면류·통조림 등 가공·간편식 식자재의 공급가를 품목·규격별로 정리했습니다. 규격과 보관 방식, 최저 공급가를 확인하세요.',
    '김치·반찬': '김치·반찬류 식자재의 공급가를 품목·규격별로 정리했습니다. 중량·포장 단위와 배송 조건을 함께 비교하세요.',
    '유제품': '유제품 식자재의 공급가를 품목·규격별로 정리했습니다. 보관 온도와 규격, 배송 조건을 함께 확인하세요.',
    '음료': '음료 식자재의 공급가를 품목·규격별로 정리했습니다. 박스 입수와 규격, 최저 공급가를 확인하세요.',
}

# 익명성·비밀정보 금지어 (생성물 전체에서 0건이어야 한다)
FORBIDDEN_LITERALS = ['김선종', '010-9048-2585', '9048-2585', 'kist8405', '사입', '주식회사', '(주)', '㈜',
                      '브릿지웍스', '담을래', '신선공간', '케이에스']
EMAIL_RE = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}')
PHONE_RE = re.compile(r'(?<!\d)0\d{1,2}[-.\s]\d{3,4}[-.\s]\d{4}(?!\d)')
# 공개 문의 메일 — 사이트에 이미 공개된 주소만 JSON-LD Organization.email 로 허용
PUBLIC_EMAILS = {'ssalsurok@gmail.com'}

# ── 고속 부팅용 정적 스냅샷 (/data/catalog.json) ──
# 구매자 화면(index.html)이 처음 그릴 때 Supabase 왕복(3.8MB·1.4~2.7초)을 기다리지 않도록,
# 같은 도메인(GitHub Pages · Fastly 엣지 캐시)에 구매자 렌더링에 필요한 필드만 담은 JSON 을 올린다.
# · note(전체의 37% · 1.15MB)는 구매자 화면이 쓰는 정규식 3종(제주 불가 · 박스 운임 · 무료배송)의
#   결과만 짧은 문자열로 다시 만든다 — listShipOf · shipNoteFree · buyShipOf · jejuInfo 결과가 원문과 100% 같다.
# · index.html 의 dbQuoteFromRow() 가 읽는 snake_case 키 모양을 그대로 유지한다.
SNAP_FMT = 1
SNAP_URL_PATH = 'data/catalog.json'
JEJU_BLOCK_RE = re.compile(r'제주\s*[·ㆍ,]?\s*도서산간\s*(?:배송\s*)?불가')
SNAP_QUOTE_KEYS = [
    'id', 'item_id', 'supplier_label', 'supplier_id', 'src', 'unit', 'moq', 'tiers',
    'jeju', 'jeju_unknown', 'c_unit', 'c_ship', 'c_fee', 'exp', 'exp_date', 'lead_days',
    'detail_page', 'pay', 'note', 'brand', 'box_qty', 'pallet_boxes', 'consign_max_per_box',
    'sample', 'real', 'purchase_count', 'purchase_qty', 'is_deal', 'deal_type', 'deal_until', 'deal_note',
    'promo', 'orig_unit', 'promo_end',
]
# index.html 의 dbQuoteFromRow 기본값과 같은 0/빈값 → 생략해도 결과가 같은 키들
SNAP_OMIT_IF_FALSY = {'jeju', 'c_fee', 'purchase_count', 'purchase_qty', 'brand', 'note',
                      'jeju_unknown', 'sample', 'is_deal', 'deal_type', 'deal_until', 'deal_note',
                      'promo', 'orig_unit', 'promo_end'}


# ── 🏷️ 행사·특가 판정 (2026-12-29, 사용자 "행사·특가 / 임박 따로 빼줘") ──
#   공개 견적(quotes_public) note 원문에 **공급사가 직접 적은 행사가·할인·특가 문구**가 있을 때만 promo=True.
#   추정·무관 문구(예: '특가·행사 옵션으로 추정 — 확인 필요', '폐쇄몰·공동구매 행사', '할인 없음',
#   '행사·대량 발주 시 사전 연락')는 넣지 않는다. index.html 의 promoFromNote() 와 같은 규칙이어야 한다.
#     · '공급가 9,500원 → 행사가 8,500원 적용'            → orig_unit=9,500
#     · '행사가 · 정상가 11,500원' (행사공문가)             → orig_unit=11,500
#     · '할인행사가 10,000원 → 7,000원'                    → orig_unit=10,000
#     · '12월 행사상품 적용가(일반 행 공급가 6,200원'      → orig_unit=6,200 · promo_end=그 달 말일
#     · '행사 상품(일반~A급 행사상품)' · '시트에서는 *행사* 표기' · '파격특가 … 기준 등록'
#       · '원문 옵션: ★초특가★…' · '원문 표기: 행사가' · "원문 '초특가 …'" · '옵션 특가중'
#       · '행사가 4,000원' (정상가 비교 없이 행사가만 표기)
PROMO_ARROW_RE = re.compile(r'공급가\s*([\d,]+)원\s*→\s*행사가\s*[\d,]+원')
PROMO_NORMAL_RE = re.compile(r'행사가\s*·\s*정상가\s*([\d,]+)원')
PROMO_HALIN_RE = re.compile(r'할인\s*행사(?:가)?\s*([\d,]+)원\s*→\s*[\d,]+원')
PROMO_MONTH_RE = re.compile(r'(\d{1,2})월\s*행사상품\s*적용가\(\s*일반\s*행\s*공급가\s*([\d,]+)원')
PROMO_TEXT_RES = [
    re.compile(r'행사\s*상품\(\s*일반~A급\s*행사상품\s*\)'),
    re.compile(r'시트에서는\s*\*행사\*\s*표기'),
    re.compile(r'파격특가\s*[\d,]+원\s*기준\s*등록'),
    re.compile(r'원문\s*옵션:\s*★?초특가★?'),
    re.compile(r'원문\s*표기:\s*행사가'),
    re.compile(r"원문\s*'[^']*(?:초특가|특가)[^']*'"),
    re.compile(r'옵션\s*특가중'),
]
PROMO_PRICE_RE = re.compile(r'행사가\s*[\d,]+원')
# 행사가 적용 종료일 — note 에 '행사가 X원 적용(2027-01-29 발주건까지 …)' 처럼 시작일이 찍힌 경우(공급사 CK 26견적)
PROMO_END_RE = re.compile(r'(\d{4}-\d{2}-\d{2})\s*발주건까지')


def won_to_int(s):
    return int(str(s).replace(',', ''))


def month_end_iso(year, month):
    nm = datetime.date(year + (1 if month == 12 else 0), (month % 12) + 1, 1)
    return (nm - datetime.timedelta(days=1)).isoformat()


def promo_info(q, today):
    """견적 note 원문에서 행사·특가 근거를 읽어 (promo, orig_unit, promo_end) 를 돌려준다."""
    n = str(q.get('note') or '')
    if not n:
        return (False, 0, '')
    me = PROMO_END_RE.search(n)
    pend = me.group(1) if me else ''
    m = PROMO_ARROW_RE.search(n)
    if m:
        return (True, won_to_int(m.group(1)), pend)
    m = PROMO_NORMAL_RE.search(n)
    if m:
        return (True, won_to_int(m.group(1)), pend)
    m = PROMO_HALIN_RE.search(n)
    if m:
        return (True, won_to_int(m.group(1)), pend)
    m = PROMO_MONTH_RE.search(n)
    if m:
        mo = int(m.group(1))
        orig = won_to_int(m.group(2))
        if 1 <= mo <= 12:
            yr = today.year - (1 if mo > today.month else 0)
            return (True, orig, pend or month_end_iso(yr, mo))
        return (True, orig, pend)
    if any(r.search(n) for r in PROMO_TEXT_RES):
        return (True, 0, pend)
    if PROMO_PRICE_RE.search(n):
        return (True, 0, pend)
    return (False, 0, '')

# Microsoft Clarity (프로젝트 zy1cn9ewwo) — 모든 공개 페이지 <head> 안에 1회 삽입 (사용자 제공 원본 그대로)
CLARITY_MARK = 'zy1cn9ewwo'
CLARITY_SNIPPET = (
    '<script type="text/javascript">\n'
    '    (function(c,l,a,r,i,t,y){\n'
    '        c[a]=c[a]||function(){(c[a].q=c[a].q||[]).push(arguments)};\n'
    '        t=l.createElement(r);t.async=1;t.src="https://www.clarity.ms/tag/"+i;\n'
    '        y=l.getElementsByTagName(r)[0];y.parentNode.insertBefore(t,y);\n'
    '    })(window, document, "clarity", "script", "zy1cn9ewwo");\n'
    '</script>'
)

# index.html 안의 마커 (다시 실행해도 같은 자리에 교체)
M_JSONLD_S, M_JSONLD_E = '<!-- SEO:JSONLD:START -->', '<!-- SEO:JSONLD:END -->'
M_CSS_S, M_CSS_E = '/* SEO:STATIC:CSS:START */', '/* SEO:STATIC:CSS:END */'
M_BLOCK_S, M_BLOCK_E = '<!-- SEO:STATIC:START -->', '<!-- SEO:STATIC:END -->'

# 구매자 화면 기본 수량 기준 택배비 판정 (index.html 의 SHIP_FREE_RE 와 동일)
SHIP_FREE_RE = re.compile(r'무료\s*배송|무료배송|택배\s*무료|배송비\s*무료|무료\s*택배')
BUY_SHIP_RE = re.compile(r'(?:^|\s·\s)(?:박스|사입) 운임:\s*(.+?)(?:\s·\s|$)')


# ───────────────────────────── 공통 유틸 ─────────────────────────────
def esc(s):
    return html.escape('' if s is None else str(s), quote=True)


def by(n):
    n = int(round(n or 0))
    return '{:,}'.format(n)


def anchor_of(pid):
    return re.sub(r'[^A-Za-z0-9_-]', '-', str(pid))


def spec_val(v):
    t = str(v or '').strip()
    if not t:
        return ''
    if re.search(r'확인\s*필요|미확인|확인\s*불가|^모름$', t):
        return ''
    return t


def json_ld(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')


# ───────────────────────────── Supabase 공개 데이터 ─────────────────────────────
def read_supa_cfg(repo_root):
    """index.html 의 공개 SUPA_CFG(url, anon) 를 읽는다. anon 공개 키만 쓴다."""
    with open(os.path.join(repo_root, 'index.html'), encoding='utf-8') as f:
        txt = f.read()
    m = re.search(r'var\s+SUPA_CFG\s*=\s*\{url:"([^"]+)",\s*anon:"([^"]+)"\}', txt)
    if not m:
        raise RuntimeError('index.html 에서 SUPA_CFG(url, anon) 를 찾지 못했습니다.')
    return m.group(1).rstrip('/'), m.group(2)


def fetch_all(base, anon, table, select, order='id', page=1000):
    rows = []
    start = 0
    while True:
        qs = urllib.parse.urlencode({'select': select, 'order': '%s.asc' % order})
        req = urllib.request.Request('%s/rest/v1/%s?%s' % (base, table, qs))
        req.add_header('apikey', anon)
        req.add_header('Authorization', 'Bearer ' + anon)
        req.add_header('Range', '%d-%d' % (start, start + page - 1))
        req.add_header('Range-Unit', 'items')
        with urllib.request.urlopen(req, timeout=60) as resp:
            chunk = json.loads(resp.read().decode('utf-8'))
        if not isinstance(chunk, list):
            raise RuntimeError('%s 응답이 배열이 아닙니다: %r' % (table, chunk))
        rows.extend(chunk)
        if len(chunk) < page:
            break
        start += page
        time.sleep(0.2)
    return rows


# ───────────────────────────── 가격·배송 계산 (index.html 구매자 기본 모드와 동일) ─────────────────────────────
def buy_tiers(q):
    return [t for t in (q.get('tiers') or []) if t and t.get('scope') != 'consign']


def consign_tiers(q):
    return [t for t in (q.get('tiers') or []) if t and t.get('scope') == 'consign']


def ship_note_free(q):
    return bool(SHIP_FREE_RE.search(str(q.get('note') or '')))


def buy_ship_of(q):
    m = BUY_SHIP_RE.search(str(q.get('note') or ''))
    return m.group(1).strip() if m else ''


def tier_for(tiers, qty):
    t = sorted(tiers or [], key=lambda x: x.get('min', 0))
    if not t:
        return {'min': 0, 'type': 'free', 'value': 0}
    pick = t[0]
    for x in t:
        if qty >= x.get('min', 0):
            pick = x
    return pick


def ship_for(tiers, qty):
    t = tier_for(tiers, qty)
    ty = t.get('type')
    val = t.get('value') or 0
    if ty == 'free':
        return 0
    if ty == 'flat':
        return val
    if ty == 'perUnit':
        return val * qty
    if ty == 'perBox':
        box = t.get('box') or 1
        return math.ceil(qty / box) * val
    return 0


def consign_fee(q, qty):
    ct = consign_tiers(q)
    if ct:
        return ship_for(ct, qty)
    return (q.get('c_fee') or 0) if q.get('c_ship') == 'sep' else 0


def list_price_of(q):
    """목록 카드 대표가 — 택배비 제외 공급가(unit 우선, 없으면 cUnit)."""
    if q.get('unit'):
        return q['unit']
    if q.get('c_unit'):
        return q['c_unit']
    return None


def list_ship_of(q, qty):
    if q.get('unit'):
        bt = buy_tiers(q)
        if not bt:
            if ship_note_free(q) or re.search(r'무료|직배', buy_ship_of(q)):
                return {'kind': 'free', 'fee': 0, 'included': False}
            return {'kind': 'unknown', 'fee': 0, 'included': False}
        fee = ship_for(bt, qty)
        if fee > 0:
            return {'kind': 'amount', 'fee': fee, 'included': False}
        if tier_for(bt, qty).get('type') == 'free':
            return {'kind': 'free', 'fee': 0, 'included': False}
        if ship_note_free(q):
            return {'kind': 'free', 'fee': 0, 'included': False}
        return {'kind': 'unknown', 'fee': 0, 'included': False}
    ct = consign_tiers(q)
    if q.get('c_ship') == 'incl' and not ct:
        return {'kind': 'free', 'fee': 0, 'included': True}
    cfee = consign_fee(q, qty)
    if cfee > 0:
        return {'kind': 'amount', 'fee': cfee, 'included': False}
    if ct:
        return {'kind': 'free', 'fee': 0, 'included': False}
    if ship_note_free(q):
        return {'kind': 'free', 'fee': 0, 'included': False}
    return {'kind': 'unknown', 'fee': 0, 'included': False}


def ship_label(si):
    if si['kind'] == 'amount':
        return '+ 택배비 ' + by(si['fee']) + '원'
    if si['kind'] == 'free':
        return '무료배송'
    return '택배비 별도'


def item_qty(qs):
    """index.html itemQty — 기본 수량(견적 MOQ 최댓값, 없으면 1)."""
    m = 1
    for q in qs:
        v = q.get('moq') or 1
        if v > m:
            m = v
    return m


def maker_key(q):
    return str(q.get('supplier_id') or q.get('supplier_label') or '')


def maker_count(qs):
    seen = set()
    for q in qs:
        k = maker_key(q)
        if k:
            seen.add(k)
    return len(seen)


def price_info(qs, qty):
    """대표 최저 공급가 견적 — 공급가 최소, 같으면 배송비가 싼(무료 포함) 견적."""
    best = None
    bestQ = None
    bestShip = float('inf')
    for q in qs:
        v = list_price_of(q)
        if v is None:
            continue
        s = list_ship_of(q, qty)
        sf = float('inf') if s['kind'] == 'unknown' else s['fee']
        better = (best is None) or (v < best - 1e-9) or (abs(v - best) < 1e-9 and sf < bestShip)
        if better:
            best = v
            bestQ = q
            bestShip = sf
    return best, bestQ


def parse_ymd(s):
    try:
        y, m, d = map(int, str(s)[:10].split('-'))
        return datetime.date(y, m, d)
    except Exception:
        return None


def exp_key(q, today):
    if q.get('exp_date'):
        d = parse_ymd(q['exp_date'])
        if d:
            days = (d - today).days
            return 'clear' if days <= 30 else ('short' if days <= 90 else 'normal')
    e = q.get('exp')
    if e in ('clear', 'short', 'normal'):
        return e
    return 'unknown'


def dp_provide(q):
    v = q.get('detail_page')
    s = '' if isinstance(v, bool) or v is None else str(v).strip()
    if v is True or s in ('제공', 'O', 'o', 'Y', 'y'):
        return True
    return bool(re.search(r'요청\s*시?\s*제공', s))


def slug_of(cat):
    return CAT_SLUG.get(cat, 'etc')


# ───────────────────────────── 고속 부팅 스냅샷 (/data/catalog.json) ─────────────────────────────
def slim_note(q):
    """장문 note → 구매자 화면이 쓰는 정규식 3종 결과만 남긴 짧은 note."""
    n = str(q.get('note') or '')
    parts = []
    if JEJU_BLOCK_RE.search(n):
        parts.append('제주·도서산간 배송 불가')
    bs = buy_ship_of(q)
    if bs:
        parts.append('박스 운임: ' + bs)
    if ship_note_free(q):
        parts.append('무료배송')
    return ' · '.join(parts)


def snap_quote(q, today=None):
    out = {}
    for k in SNAP_QUOTE_KEYS:
        if k == 'note':
            s = slim_note(q)
            if s:
                out[k] = s
            continue
        if k in ('promo', 'orig_unit', 'promo_end'):
            continue   # 아래에서 note 원문 기준으로 계산해 넣는다
        v = q.get(k)
        if v is None:
            continue
        if k in SNAP_OMIT_IF_FALSY and not v:
            continue
        out[k] = v
    out['real'] = True   # quotes_public 공개 견적은 모두 실단가(real=true)
    # 🏷️ 행사·특가 (2026-12-29) — 최소 필드: promo(근거 있음) · orig_unit(정상 공급가) · promo_end(행사 종료일)
    if today is not None:
        pr, orig, pend = promo_info(q, today)
        if pr:
            out['promo'] = True
            if orig:
                out['orig_unit'] = orig
            if pend:
                out['promo_end'] = pend
    return out


def build_snapshot(products, quotes, reviews, cat, now_kst):
    """구매자 첫 화면용 슬림 스냅샷 — 공개 품목 2,568 + 공개 견적 2,871 (note 슬림화)."""
    pmap = {p['id']: p for p in products}
    item_ids = [r['id'] for r in cat['rows']]           # 견적이 있는 공개 품목 (2,568)
    items = []
    for pid in item_ids:
        p = pmap.get(pid)
        if not p:
            continue
        items.append({'id': p['id'], 'cat': p.get('cat') or '', 'name': p.get('name') or '',
                      'unit': p.get('unit') or '개', 'specs': p.get('specs') or {}})
    # 2026-12-28 1단계 중복 병합 별칭 — 구 품목 id(?item=구id) → 대표 품목 id (products.specs.merged_into)
    # 스냅샷에는 공개 견적이 있는 품목만 담기므로, 구 id 도 깨지지 않게 별칭 맵을 함께 내보낸다.
    item_idset = set(item_ids)
    raw_alias = {}
    for p in products:
        sp = p.get('specs')
        if isinstance(sp, dict):
            mi = sp.get('merged_into')
            if mi and str(mi) != str(p['id']):
                raw_alias[str(p['id'])] = str(mi)
    aliases = {}
    for old in raw_alias:
        cur, seen = old, set()
        while cur in raw_alias and cur not in seen:
            seen.add(cur)
            cur = raw_alias[cur]
        if cur != old and cur in item_idset:
            aliases[old] = cur
    pub = [q for q in quotes if q.get('real') is True and q.get('active') is not False]
    pub_ids = set(item_ids)
    snap_today = now_kst.date()
    qlist = [snap_quote(q, snap_today) for q in pub if q.get('item_id') in pub_ids]
    rev = [{'id': r.get('id'), 'quote_id': r.get('quote_id'), 'supplier_label': r.get('supplier_label') or '',
            'score': r.get('score'), 'lead_days': r.get('lead_days'), 'cs_ok': r.get('cs_ok'),
            'text': r.get('text') or '', 'buyer_label': r.get('buyer_label') or '',
            'created_at': r.get('created_at')} for r in (reviews or [])]
    st = cat['stats']
    return {
        'fmt': SNAP_FMT,
        'v': now_kst.strftime('%Y-%m-%dT%H:%M:%S+09:00'),
        'stats': {'items': len(items), 'quotes': len(qlist), 'suppliers': st['suppliers'], 'comparable': st['comparable']},
        'aliases': aliases,
        'items': items,
        'quotes': qlist,
        'reviews': rev,
    }


# ───────────────────────────── 모델 만들기 ─────────────────────────────
def build_catalog(products, quotes, today):
    pmap = {p['id']: p for p in products}
    pub_quotes = [q for q in quotes if q.get('real') is True and q.get('active') is not False]
    by_item = {}
    for q in pub_quotes:
        if q.get('item_id') in pmap:
            by_item.setdefault(q['item_id'], []).append(q)

    rows = []
    for pid, qs in by_item.items():
        p = pmap[pid]
        qty = item_qty(qs)
        best, bestQ = price_info(qs, qty)
        if bestQ is None:
            continue
        cat = p.get('cat') or '기타'
        specs = p.get('specs') or {}
        si = list_ship_of(bestQ, qty)
        code = str(bestQ.get('supplier_label') or '')
        if not re.match(r'^공급사 [A-Z]{1,2}$', code):
            code = '익명 공급사'
        rows.append({
            'id': pid, 'anchor': anchor_of(pid), 'cat': cat, 'slug': slug_of(cat),
            'name': str(p.get('name') or '').strip(), 'unit': str(p.get('unit') or '개'),
            'size': spec_val(specs.get('size')), 'temp': spec_val(specs.get('temp')),
            'origin': spec_val(specs.get('origin')), 'shelf': spec_val(specs.get('shelf')),
            'makers': maker_count(qs), 'quotes': len(qs),
            'price': best, 'price_label': by(best), 'code': code,
            'ship': ship_label(si), 'ship_kind': si['kind'], 'qty': qty,
        })

    def sort_key(r):
        return (-r['makers'], -r['quotes'], r['price'], r['name'], r['id'])

    # 카테고리 순서: CAT_ORDER 우선, 그 밖은 뒤
    rows.sort(key=lambda r: (CAT_ORDER.index(r['cat']) if r['cat'] in CAT_ORDER else len(CAT_ORDER),) + sort_key(r))

    cats_map = {}
    for r in rows:
        cats_map.setdefault(r['cat'], []).append(r)

    categories = []
    for cat in CAT_ORDER + [c for c in cats_map if c not in CAT_ORDER]:
        crows = cats_map.get(cat)
        if not crows:
            continue
        sups = set()
        cquotes = 0
        for r in crows:
            cquotes += r['quotes']
            # 카테고리 공급사 수는 별도 집계(아래 전체 맵에서)
        categories.append({'cat': cat, 'slug': slug_of(cat), 'emoji': CAT_EMOJI.get(cat, '📦'),
                           'items': len(crows), 'quotes': cquotes, 'rows': crows, 'sups': 0})
    # 카테고리별 실제 공급사 수 계산
    cat_sups = {}
    for pid, qs in by_item.items():
        cat = (pmap[pid].get('cat') or '기타')
        cat_sups.setdefault(cat, set())
        for q in qs:
            cat_sups[cat].add(maker_key(q))
    for c in categories:
        c['sups'] = len(cat_sups.get(c['cat'], ()))

    # 전체 통계 (index.html paintHero / paintBuyerList 기본 모드와 동일)
    all_sups = set(maker_key(q) for q in pub_quotes) - {''}
    hero_min = None
    hero_free = 0
    comparable = 0
    for r in rows:
        qs = by_item[r['id']]
        if hero_min is None or r['price'] < hero_min:
            hero_min = r['price']
        qty = r['qty']
        free = False
        for q in qs:
            v = list_price_of(q)
            if v is not None and (hero_min is None or v < hero_min):
                hero_min = v
            if list_ship_of(q, qty)['kind'] == 'free':
                free = True
        if free:
            hero_free += 1
        if sum(1 for q in qs if list_price_of(q) is not None) >= 2:
            comparable += 1

    total_quotes = sum(r['quotes'] for r in rows)
    deal_qs = [q for q in pub_quotes if q.get('is_deal') is True or exp_key(q, today) == 'clear']
    deal_n = len(deal_qs)
    deal_items = len(set(q.get('item_id') for q in deal_qs if q.get('item_id') in by_item))
    # 🏷️ 행사·특가 (note 근거) · ⏰ 임박·단기 (exp == 'short') — 전용 칩 2개의 품목 수
    promo_qs = [q for q in pub_quotes if promo_info(q, today)[0] and q.get('item_id') in by_item]
    promo_items = len(set(q.get('item_id') for q in promo_qs))
    short_qs = [q for q in pub_quotes if q.get('exp') == 'short' and q.get('item_id') in by_item]
    short_items = len(set(q.get('item_id') for q in short_qs))
    dp_n = sum(1 for q in pub_quotes if dp_provide(q))
    cheap_n = sum(1 for r in rows if r['price'] is not None and r['price'] <= 1000)
    cat_counts = {}
    for r in rows:
        cat_counts[r['cat']] = cat_counts.get(r['cat'], 0) + 1

    ranked = sorted(rows, key=lambda r: (-r['makers'], -r['quotes'], r['price'], r['name'], r['id']))

    return {
        'rows': rows,
        'categories': categories,
        'top_home': ranked[:30],
        'top_index': ranked[:100],
        'stats': {
            'suppliers': len(all_sups),
            'items': len(rows),
            'quotes': total_quotes,
            'comparable': comparable,
            'hero_min': hero_min if hero_min is not None else 0,
            'hero_free': hero_free,
            'deal': deal_n,
            'deal_items': deal_items,
            'promo': len(promo_qs),
            'promo_items': promo_items,
            'short_items': short_items,
            'cheap': cheap_n,
            'dp': dp_n,
            'cat_counts': cat_counts,
            'date': today.isoformat(),
            'date_dot': today.strftime('%Y.%m.%d'),
        },
        'today': today,
    }


# ───────────────────────────── HTML 조각 ─────────────────────────────
def table_html(rows, link_rows=False):
    head = ('<thead><tr>'
            '<th scope="col">품목명</th><th scope="col">규격</th><th scope="col">익명 코드</th>'
            '<th scope="col" class="num">최저 공급가</th><th scope="col">배송 조건</th>'
            '<th scope="col" class="num">비교 수</th></tr></thead>')
    out = ['<div class="tw"><table class="price-table">', head, '<tbody>']
    for r in rows:
        sub = ' · '.join(x for x in (r['temp'], r['origin']) if x)
        nm = esc(r['name'])
        if link_rows:
            nm_html = '<a class="nm" href="/catalog/%s.html#i-%s">%s</a>' % (esc(r['slug']), esc(r['anchor']), nm)
        else:
            nm_html = '<span class="nm">%s</span>' % nm
        sub_html = ('<span class="sub">%s</span>' % esc(sub)) if sub else ''
        size_html = esc(r['size']) if r['size'] else '—'
        ship_cls = {'free': 'free', 'amount': 'amount', 'unknown': 'unknown'}.get(r['ship_kind'], 'unknown')
        ship_title = ''
        if r['qty'] > 1:
            ship_title = ' title="기본 수량 %d%s 기준"' % (r['qty'], esc(r['unit']))
        cmp_title = '공급사 %d곳 · 견적 %d개' % (r['makers'], r['quotes'])
        out.append(
            '<tr id="i-%s">'
            '<td class="c-name">%s%s</td>'
            '<td class="c-size">%s</td>'
            '<td><span class="code">%s</span></td>'
            '<td class="num c-price"><b>%s원</b><span class="unit">/%s</span></td>'
            '<td><span class="ship %s"%s>%s</span></td>'
            '<td class="num c-cmp" title="%s"><b>%d곳</b></td>'
            '</tr>' % (
                esc(r['anchor']), nm_html, sub_html, size_html, esc(r['code']),
                esc(r['price_label']), esc(r['unit']), ship_cls, ship_title, esc(r['ship']),
                esc(cmp_title), r['makers'],
            )
        )
    out.append('</tbody></table></div>')
    return '\n'.join(out)


CATALOG_CSS = r'''
:root{
  --bg:#f1f4f8; --surface:#ffffff; --surface2:#f7f9fc; --line:#dce2ea; --line2:#edf0f5;
  --ink:#0b1626; --ink2:#46536a; --ink3:#7b8798;
  --head-bg:#0F2544; --head-ink:#ffffff; --link:#0F2544;
  --emerald:#059669; --emerald-bg:#e2f6ee; --emerald-ink:#04603f;
  --chip:#eef2f7;
  --mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
  --sans:Pretendard,-apple-system,BlinkMacSystemFont,'Apple SD Gothic Neo','Malgun Gothic',system-ui,sans-serif;
}
@media (prefers-color-scheme:dark){
  :root{
    --bg:#070d16; --surface:#0e1725; --surface2:#121d2e; --line:#1e2c3f; --line2:#17243a;
    --ink:#e9eff8; --ink2:#a6b3c5; --ink3:#7f8ea3;
    --head-bg:#0b1524; --head-ink:#eaf1fb; --link:#9cc8ff;
    --emerald:#41d69d; --emerald-bg:#0b2a20; --emerald-ink:#8ff0c8;
    --chip:#1a2739;
  }
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;padding:0}
body{background:var(--bg);color:var(--ink);font-family:var(--sans);font-size:14px;line-height:1.55;-webkit-font-smoothing:antialiased}
a{color:var(--link);text-decoration:none}
a:hover{text-decoration:underline}
.wrap{max-width:1120px;margin:0 auto;padding:0 16px}
.site-head{background:var(--head-bg);color:var(--head-ink)}
.head-in{display:flex;align-items:center;justify-content:space-between;gap:12px;min-height:56px;flex-wrap:wrap;padding-top:8px;padding-bottom:8px}
.brand{color:var(--head-ink);font-weight:900;font-size:20px;letter-spacing:-.03em;text-decoration:none;display:inline-flex;align-items:baseline;gap:6px}
.brand .dot{color:#34d399}
.brand small{font-size:11px;font-weight:600;opacity:.72;letter-spacing:0}
.site-head nav{display:flex;gap:14px;flex-wrap:wrap;font-size:12.5px;font-weight:700}
.site-head nav a{color:var(--head-ink);opacity:.9;text-decoration:none}
.site-head nav a:hover{opacity:1;text-decoration:underline}
main{padding:18px 0 28px}
.crumb{font-size:12px;color:var(--ink3);margin:0 0 10px}
.crumb a{color:var(--ink3)}
.crumb span{color:var(--ink2);font-weight:700}
.hero{background:var(--surface);border:1px solid var(--line);border-radius:16px;padding:18px 18px 16px;margin:0 0 14px}
.hero h1{margin:0 0 6px;font-size:22px;line-height:1.3;letter-spacing:-.03em}
.hero .stats{margin:0 0 8px;font-size:13px;color:var(--ink2);font-weight:700}
.hero .stats b{font-family:var(--mono);color:var(--ink)}
.hero p{margin:0;color:var(--ink2);font-size:13px}
.hero .meta{margin-top:8px;font-size:11.5px;color:var(--ink3)}
.cta{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}
.btn{display:inline-flex;align-items:center;gap:6px;padding:9px 14px;border-radius:10px;font-size:13px;font-weight:800;text-decoration:none;border:1px solid var(--line);background:var(--surface2);color:var(--ink)}
.btn.primary{background:var(--emerald);border-color:var(--emerald);color:#fff}
.btn:hover{text-decoration:none;filter:brightness(1.03)}
h2.sec{font-size:16px;margin:20px 0 8px;letter-spacing:-.02em}
p.sec-lead{margin:0 0 10px;font-size:12.5px;color:var(--ink2)}
.cat-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:10px}
.cat-card{display:flex;flex-direction:column;gap:3px;background:var(--surface);border:1px solid var(--line);border-radius:13px;padding:12px 13px;text-decoration:none;color:var(--ink)}
.cat-card:hover{border-color:var(--emerald);text-decoration:none}
.cat-card .ci{font-size:19px;line-height:1}
.cat-card b{font-size:14.5px;letter-spacing:-.02em}
.cat-card span{font-size:11.5px;color:var(--ink2)}
.cat-card em{font-style:normal;font-size:11.5px;font-weight:800;color:var(--emerald-ink);margin-top:3px}
.tw{overflow-x:auto;-webkit-overflow-scrolling:touch;background:var(--surface);border:1px solid var(--line);border-radius:12px}
.price-table{width:100%;border-collapse:collapse;font-size:12.5px;min-width:760px}
.price-table th{text-align:left;font-size:11px;color:var(--ink3);font-weight:700;padding:8px 10px;border-bottom:1px solid var(--line);background:var(--surface2);white-space:nowrap}
.price-table td{padding:8px 10px;border-bottom:1px solid var(--line2);vertical-align:middle}
.price-table tr:last-child td{border-bottom:0}
.price-table tr:target{background:var(--emerald-bg)}
.price-table .num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
.price-table .c-name{min-width:210px}
.price-table .nm{font-weight:800;color:var(--ink);letter-spacing:-.01em}
.price-table a.nm:hover{text-decoration:underline}
.price-table .sub{display:block;font-size:10.5px;color:var(--ink3);margin-top:1px;font-weight:500}
.price-table .c-size{color:var(--ink2);font-size:12px;white-space:nowrap}
.price-table .code{display:inline-block;padding:1px 6px;border-radius:6px;background:var(--chip);border:1px solid var(--line);font-size:11px;font-weight:700;white-space:nowrap}
.price-table td.c-price b{font-family:var(--mono);font-size:13px}
.price-table .unit{font-size:10.5px;color:var(--ink3)}
.price-table .ship{font-size:11.5px;white-space:nowrap}
.price-table .ship.free{color:var(--emerald-ink);font-weight:800}
.price-table .ship.amount{color:var(--ink2)}
.price-table .ship.unknown{color:var(--ink3)}
.price-table td.c-cmp b{font-family:var(--mono)}
.note{margin:8px 0 0;font-size:11px;color:var(--ink3);line-height:1.6}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:0}
.chip{display:inline-flex;align-items:center;gap:4px;padding:6px 11px;border:1px solid var(--line);border-radius:999px;background:var(--surface);font-size:12px;font-weight:700;color:var(--ink);text-decoration:none}
.chip:hover{border-color:var(--emerald);text-decoration:none}
.chip b{font-family:var(--mono);font-size:11px;color:var(--ink3)}
.chip.cur{background:var(--emerald-bg);border-color:var(--emerald);color:var(--emerald-ink)}
.faq{background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:6px 18px;margin-top:10px}
.faq h3{font-size:13.5px;margin:14px 0 4px}
.faq p{margin:0 0 12px;font-size:12.5px;color:var(--ink2)}
.site-foot{margin-top:26px;border-top:1px solid var(--line);background:var(--surface);padding:18px 0 24px;font-size:12px;color:var(--ink2)}
.site-foot p{margin:0 0 6px}
.site-foot .fin{color:var(--ink3);font-size:11px;margin-top:8px}
.site-foot a{font-weight:700}
@media (max-width:640px){
  .hero h1{font-size:19px}
  .wrap{padding:0 12px}
  .hero{padding:14px 14px 13px}
}
'''

HOME_CSS = r'''
.seostatic{margin:18px 0 8px;padding:16px 16px 14px;border:1px solid var(--line);border-radius:14px;background:var(--surface)}
.seostatic h2{margin:0 0 4px;font-size:17px;letter-spacing:-.02em}
.seostatic h3{margin:14px 0 6px;font-size:13.5px}
.seostatic .ss-stats{margin:0 0 6px;font-size:12.5px;color:var(--ink2)}
.seostatic .ss-stats b{color:var(--ink);font-family:var(--mono)}
.seostatic .ss-lead{margin:0 0 10px;font-size:12px;color:var(--ink2);line-height:1.55}
.seostatic .ss-cats{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 6px}
.seostatic .ss-cat{display:inline-flex;align-items:center;gap:4px;padding:5px 10px;border:1px solid var(--line);border-radius:999px;background:var(--surface2);color:var(--ink);font-size:12px;font-weight:700;text-decoration:none}
.seostatic .ss-cat:hover{border-color:var(--emerald)}
.seostatic .ss-cat b{font-family:var(--mono);font-size:11px;color:var(--ink3)}
.seostatic .tw{overflow-x:auto;-webkit-overflow-scrolling:touch;border:1px solid var(--line);border-radius:10px}
.seostatic .price-table{width:100%;border-collapse:collapse;font-size:12px;min-width:700px}
.seostatic .price-table th{text-align:left;font-size:11px;color:var(--ink3);font-weight:700;padding:7px 9px;border-bottom:1px solid var(--line);background:var(--surface2);white-space:nowrap}
.seostatic .price-table td{padding:7px 9px;border-bottom:1px solid var(--line2);vertical-align:middle}
.seostatic .price-table tr:last-child td{border-bottom:0}
.seostatic .price-table .num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
.seostatic .price-table .nm{font-weight:700;color:var(--ink);text-decoration:none}
.seostatic .price-table a.nm:hover{text-decoration:underline}
.seostatic .price-table .sub{display:block;font-size:10.5px;color:var(--ink3);margin-top:1px}
.seostatic .price-table .code{display:inline-block;padding:1px 6px;border-radius:6px;background:var(--surface2);border:1px solid var(--line);font-size:11px;font-weight:700;white-space:nowrap}
.seostatic .price-table td.c-price b{font-family:var(--mono);font-size:12.5px}
.seostatic .price-table .unit{font-size:10.5px;color:var(--ink3)}
.seostatic .price-table .ship{font-size:11px;white-space:nowrap}
.seostatic .price-table .ship.free{color:var(--emerald-ink);font-weight:800}
.seostatic .price-table .ship.amount{color:var(--ink2)}
.seostatic .price-table .ship.unknown{color:var(--ink3)}
.seostatic .ss-more{margin:10px 0 0;font-size:12.5px;font-weight:800}
.seostatic .ss-more a{color:var(--emerald-ink)}
.seostatic .ss-note{margin:6px 0 0;font-size:11px;color:var(--ink3);line-height:1.5}
'''


def page_shell(title, desc, canonical, css, body, ld_json):
    """정적 카탈로그 페이지 공통 HTML 골격."""
    return (
        '<!DOCTYPE html>\n<html lang="ko">\n<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<meta name="color-scheme" content="light dark">\n'
        '<title>%s</title>\n'
        '<meta name="description" content="%s">\n'
        '<link rel="canonical" href="%s">\n'
        '<meta property="og:type" content="website">\n'
        '<meta property="og:site_name" content="쌀수록">\n'
        '<meta property="og:locale" content="ko_KR">\n'
        '<meta property="og:title" content="%s">\n'
        '<meta property="og:description" content="%s">\n'
        '<meta property="og:url" content="%s">\n'
        '<meta property="og:image" content="%s/og-image.png">\n'
        '<meta name="twitter:card" content="summary_large_image">\n'
        '<link rel="icon" href="/favicon.ico" sizes="32x32">\n'
        '<link rel="icon" type="image/svg+xml" href="/favicon.svg">\n'
        '<link rel="apple-touch-icon" href="/apple-touch-icon.png">\n'
        '<meta name="theme-color" content="#0F2544">\n'
        '<style>%s</style>\n'
        '<script type="application/ld+json">%s</script>\n'
        '%s\n'
        '</head>\n<body>\n%s\n</body>\n</html>\n'
    ) % (esc(title), esc(desc), esc(canonical), esc(title), esc(desc), esc(canonical), SITE, css, ld_json, CLARITY_SNIPPET, body)


def site_header():
    return (
        '<header class="site-head"><div class="wrap head-in">'
        '<a class="brand" href="%s/">쌀수록<span class="dot">.</span> <small>B2B 식자재 단가 비교</small></a>'
        '<nav aria-label="주요 메뉴">'
        '<a href="%s/">단가 비교</a>'
        '<a href="%s/catalog/">단가 카탈로그</a>'
        '<a href="%s/join/">입점·단가표 등록</a>'
        '</nav></div></header>'
    ) % (SITE, SITE, SITE, SITE)


def site_footer():
    return (
        '<footer class="site-foot"><div class="wrap">'
        '<p><b>쌀수록.</b> — 가격의 마침표 · B2B 식자재 단가 비교</p>'
        '<p><a href="%s/">실시간 단가 비교</a> · <a href="%s/catalog/">단가 카탈로그</a> · '
        '<a href="%s/join/">공급사 입점·단가표 등록</a> · <a href="%s/privacy/">개인정보처리방침</a></p>'
        '<p class="fin">최저 공급가는 택배비를 뺀 공급가이며, 배송 조건은 쌀수록 기본 수량 기준입니다. '
        '가격·구성은 공급사 사정에 따라 바뀔 수 있어 최신 단가는 쌀수록 메인에서 확인하세요. '
        '공급사 상호는 익명 코드로 표시되며 실제 상호는 거래 연결 시 안내됩니다. © 쌀수록</p>'
        '</div></footer>'
    ) % (SITE, SITE, SITE, SITE)


def cat_chips(categories, current_slug=None):
    out = ['<nav class="chips" aria-label="카테고리별 식자재 단가표">']
    for c in categories:
        cls = 'chip cur' if c['slug'] == current_slug else 'chip'
        out.append('<a class="%s" href="/catalog/%s.html">%s %s <b>%s</b></a>' % (
            cls, esc(c['slug']), c['emoji'], esc(c['cat']), by(c['items'])))
    out.append('</nav>')
    return ''.join(out)


# ───────────────────────────── JSON-LD ─────────────────────────────
def home_jsonld(cat):
    st = cat['stats']
    graph = [
        {
            '@type': 'WebSite', '@id': SITE + '/#website', 'name': '쌀수록', 'alternateName': ['쌀수록.', 'ssalsurok'],
            'url': SITE + '/', 'inLanguage': 'ko-KR',
            'description': HOME_DESC,
            'publisher': {'@id': SITE + '/#organization'},
        },
        {
            '@type': 'Organization', '@id': SITE + '/#organization', 'name': '쌀수록', 'alternateName': ['쌀수록.', 'ssalsurok'],
            'url': SITE + '/',
            'logo': SITE + '/og-image.png',
            'email': 'ssalsurok@gmail.com',
            'description': '가격의 마침표, 쌀수록 — B2B 식자재 단가 비교 플랫폼',
        },
    ]
    items = []
    for i, r in enumerate(cat['top_home'], 1):
        items.append({
            '@type': 'ListItem', 'position': i,
            'url': '%s/catalog/%s.html#i-%s' % (SITE, r['slug'], r['anchor']),
            'name': r['name'],
            'description': '규격 %s · 최저 공급가 %s원/%s · 공급사 %d곳 비교' % (
                r['size'] or '-', r['price_label'], r['unit'], r['makers']),
        })
    graph.append({
        '@type': 'ItemList', '@id': SITE + '/#catalog-top-items',
        'name': '쌀수록 B2B 식자재 대표 품목 — 최저 공급가 비교',
        'numberOfItems': len(items), 'itemListElement': items,
    })
    return json_ld({'@context': 'https://schema.org', '@graph': graph})


def catalog_index_jsonld(cat):
    st = cat['stats']
    crumbs = {
        '@type': 'BreadcrumbList', '@id': SITE + '/catalog/#breadcrumb',
        'itemListElement': [
            {'@type': 'ListItem', 'position': 1, 'name': '쌀수록', 'item': SITE + '/'},
            {'@type': 'ListItem', 'position': 2, 'name': '단가 카탈로그', 'item': SITE + '/catalog/'},
        ],
    }
    page = {
        '@type': 'CollectionPage', '@id': SITE + '/catalog/#page', 'url': SITE + '/catalog/',
        'name': 'B2B 식자재 단가 카탈로그 | 쌀수록', 'inLanguage': 'ko-KR',
        'description': '쌀수록 B2B 식자재 단가 카탈로그 — 공급사 %d곳 · %s개 품목 · %s개 실단가 견적.' % (
            st['suppliers'], by(st['items']), by(st['quotes'])),
        'isPartOf': {'@id': SITE + '/#website'},
        'breadcrumb': {'@id': SITE + '/catalog/#breadcrumb'},
        'mainEntity': {'@id': SITE + '/catalog/#top-items'},
    }
    cats = {
        '@type': 'ItemList', '@id': SITE + '/catalog/#categories', 'name': '카테고리별 식자재 단가표',
        'numberOfItems': len(cat['categories']),
        'itemListElement': [
            {'@type': 'ListItem', 'position': i, 'name': c['cat'] + ' 식자재 단가표',
             'url': '%s/catalog/%s.html' % (SITE, c['slug'])}
            for i, c in enumerate(cat['categories'], 1)
        ],
    }
    items = []
    for i, r in enumerate(cat['top_index'], 1):
        items.append({
            '@type': 'ListItem', 'position': i,
            'url': '%s/catalog/%s.html#i-%s' % (SITE, r['slug'], r['anchor']),
            'name': r['name'],
            'description': '규격 %s · 최저 공급가 %s원/%s · 공급사 %d곳 비교' % (
                r['size'] or '-', r['price_label'], r['unit'], r['makers']),
        })
    top = {
        '@type': 'ItemList', '@id': SITE + '/catalog/#top-items',
        'name': '쌀수록 B2B 식자재 대표 품목 100 — 비교 공급사 많은 순',
        'numberOfItems': len(items), 'itemListElement': items,
    }
    return json_ld({'@context': 'https://schema.org', '@graph': [crumbs, page, cats, top]})


def category_jsonld(cat, c):
    st = cat['stats']
    slug = c['slug']
    url = '%s/catalog/%s.html' % (SITE, slug)
    crumbs = {
        '@type': 'BreadcrumbList', '@id': url + '#breadcrumb',
        'itemListElement': [
            {'@type': 'ListItem', 'position': 1, 'name': '쌀수록', 'item': SITE + '/'},
            {'@type': 'ListItem', 'position': 2, 'name': '단가 카탈로그', 'item': SITE + '/catalog/'},
            {'@type': 'ListItem', 'position': 3, 'name': c['cat'] + ' 식자재 단가표', 'item': url},
        ],
    }
    page = {
        '@type': 'CollectionPage', '@id': url + '#page', 'url': url,
        'name': '%s 식자재 단가표 — 최저 공급가 비교 | 쌀수록' % c['cat'], 'inLanguage': 'ko-KR',
        'description': '%s 식자재 %s개 품목 · %s개 실단가 견적 · 공급사 %d곳을 비교한 B2B 단가표.' % (
            c['cat'], by(c['items']), by(c['quotes']), c['sups']),
        'isPartOf': {'@id': SITE + '/#website'},
        'breadcrumb': {'@id': url + '#breadcrumb'},
        'mainEntity': {'@id': url + '#items'},
    }
    items = []
    for i, r in enumerate(c['rows'], 1):
        items.append({
            '@type': 'ListItem', 'position': i, 'url': '%s#i-%s' % (url, r['anchor']), 'name': r['name'],
            'description': '규격 %s · 최저 공급가 %s원/%s · 공급사 %d곳 비교' % (
                r['size'] or '-', r['price_label'], r['unit'], r['makers']),
        })
    lst = {
        '@type': 'ItemList', '@id': url + '#items',
        'name': '%s 식자재 단가표 — 최저 공급가 비교' % c['cat'],
        'numberOfItems': len(items), 'itemListElement': items,
    }
    return json_ld({'@context': 'https://schema.org', '@graph': [crumbs, page, lst]})


# ───────────────────────────── 페이지 생성 ─────────────────────────────
def catalog_index_desc(st):
    return '쌀수록 B2B 식자재 단가 카탈로그 — %s개 품목의 최저 공급가와 배송 조건, 비교 공급사 수를 한눈에.' % by(st['items'])


def category_desc(c):
    desc = '%s 식자재 %s개 품목 최저 공급가와 배송 조건 비교 — 공급사 익명 코드 포함, 쌀수록 B2B 단가표.' % (
        c['cat'], by(c['items']))
    while len(desc) < 55:
        desc += ' 실단가 견적 기준.'
    return desc


def build_catalog_index(cat):
    st = cat['stats']
    date = st['date']
    title = 'B2B 식자재 단가 카탈로그 — 품목별 최저 공급가 비교 | 쌀수록'
    desc = catalog_index_desc(st)
    canonical = SITE + '/catalog/'

    cards = []
    for c in cat['categories']:
        cards.append(
            '<a class="cat-card" href="/catalog/%s.html">'
            '<span class="ci" aria-hidden="true">%s</span><b>%s</b>'
            '<span>%s개 품목 · %s개 견적 · 공급사 %d곳</span>'
            '<em>%s 단가표 보기 →</em></a>' % (
                esc(c['slug']), c['emoji'], esc(c['cat']), by(c['items']), by(c['quotes']), c['sups'], esc(c['cat']))
        )

    body = (
        '%s\n'
        '<main><div class="wrap">\n'
        '<nav class="crumb" aria-label="위치"><a href="%s/">쌀수록</a> › <span>단가 카탈로그</span></nav>\n'
        '<section class="hero">\n'
        '  <h1>B2B 식자재 단가 카탈로그</h1>\n'
        '  <p class="stats">공급사 <b>%d</b>곳 · <b>%s</b>개 품목 · <b>%s</b>개 실단가 견적 · 비교 가능 <b>%s</b>개 품목</p>\n'
        '  <p>식자재 도매·위탁 셀러를 위한 품목별 공급가(택배비 제외)와 배송 조건, 비교 공급사 수를 정리한 카탈로그입니다. '
        '공급사 상호는 익명 코드로 표시되며, 거래 연결을 요청하면 담당자가 확인 후 연결해 드립니다.</p>\n'
        '  <p class="meta">기준일 %s · 공개 실단가 견적 기준 · 배송 조건은 기본 수량 기준</p>\n'
        '  <div class="cta"><a class="btn primary" href="%s/">쌀수록에서 실시간 단가 비교하기 →</a>'
        '<a class="btn" href="%s/join/">공급사 입점·단가표 등록 →</a></div>\n'
        '</section>\n'
        '<h2 class="sec">카테고리별 식자재 단가표</h2>\n'
        '<p class="sec-lead">카테고리를 고르면 해당 카테고리의 전체 품목을 최저 공급가·배송 조건·비교 수와 함께 볼 수 있습니다.</p>\n'
        '<div class="cat-grid">\n%s\n</div>\n'
        '<h2 class="sec">대표 품목 100선 — 비교 공급사가 많은 순</h2>\n'
        '<p class="sec-lead">여러 공급사의 견적을 나란히 비교할 수 있는 품목부터 보여 드립니다. 같은 공급사 수·견적 수면 최저 공급가가 낮은 순입니다.</p>\n'
        '%s\n'
        '<p class="note">최저 공급가는 택배비를 뺀 공급가이며, 배송 조건은 쌀수록 기본 수량 기준입니다(대부분 1개). '
        '수량별 택배비·소비기한·결제조건은 쌀수록 메인에서 품목을 눌러 비교할 수 있습니다. 가격·구성은 공급사 사정으로 바뀔 수 있습니다.</p>\n'
        '<h2 class="sec">쌀수록 단가 카탈로그 안내</h2>\n'
        '<div class="faq">\n'
        '  <h3>쌀수록은 어떤 서비스인가요?</h3>\n'
        '  <p>쌀수록은 식당·급식·공구마켓·위탁 셀러를 위해 B2B 식자재의 공급가와 수량별 택배비, 소비기한, 결제조건을 한눈에 비교하고 거래 연결을 요청하는 단가 비교 플랫폼입니다. 초기 구매 알선(중개수수료 0원 · 공급사 직입금)으로 운영됩니다.</p>\n'
        '  <h3>최저 공급가와 배송 조건은 어떻게 봐야 하나요?</h3>\n'
        '  <p>표에 적힌 최저 공급가는 택배비를 뺀 공급가이고, 그 옆에 대표 견적의 배송 조건(무료배송 / + 택배비 N원 / 택배비 별도)을 따로 적었습니다. 배송 조건은 쌀수록 기본 수량 기준이며, 수량별 택배비 구간은 메인 비교 창에서 자동 계산됩니다.</p>\n'
        '  <h3>공급사 이름 대신 익명 코드가 보이는 이유는?</h3>\n'
        '  <p>공급사 상호는 공급사 코드(공급사 A·B·CH 등)로 가려서 표시합니다. 거래 연결을 요청하면 담당자가 확인한 뒤 실제 공급사와 연결해 드립니다.</p>\n'
        '  <h3>이 카탈로그의 숫자는 언제 기준인가요?</h3>\n'
        '  <p>%s 기준으로 쌀수록에 공개된 실단가 견적을 정리했습니다. 가격·구성은 공급사 사정에 따라 바뀔 수 있으니 최신 단가는 쌀수록 메인에서 확인하세요.</p>\n'
        '</div>\n'
        '</div></main>\n%s\n'
    ) % (site_header(), SITE, st['suppliers'], by(st['items']), by(st['quotes']), by(st['comparable']),
         date, SITE, SITE, '\n'.join(cards), table_html(cat['top_index'], link_rows=True), date, site_footer())

    return page_shell(title, desc, canonical, CATALOG_CSS, body, catalog_index_jsonld(cat))


def build_category_page(cat, c):
    st = cat['stats']
    date = st['date']
    slug = c['slug']
    url = '%s/catalog/%s.html' % (SITE, slug)
    title = '%s 식자재 단가표 — 최저 공급가 비교 | 쌀수록' % c['cat']
    desc = category_desc(c)
    intro = CAT_INTRO.get(c['cat'], '%s 식자재의 B2B 공급가를 품목·규격별로 정리했습니다.' % c['cat'])
    others = [x for x in cat['categories'] if x['slug'] != slug]

    body = (
        '%s\n'
        '<main><div class="wrap">\n'
        '<nav class="crumb" aria-label="위치"><a href="%s/">쌀수록</a> › <a href="/catalog/">단가 카탈로그</a> › <span>%s</span></nav>\n'
        '<section class="hero">\n'
        '  <h1>%s 식자재 단가표</h1>\n'
        '  <p class="stats">%s개 품목 · %s개 실단가 견적 · 공급사 %d곳</p>\n'
        '  <p>%s</p>\n'
        '  <p class="meta">기준일 %s · 최저 공급가는 택배비를 뺀 공급가 · 배송 조건은 기본 수량 기준</p>\n'
        '  <div class="cta"><a class="btn primary" href="%s/">쌀수록에서 %s 실시간 단가 비교하기 →</a>'
        '<a class="btn" href="%s/join/">공급사 입점·단가표 등록 →</a></div>\n'
        '</section>\n'
        '<h2 class="sec">%s 품목 단가표 — 비교 공급사가 많은 순</h2>\n'
        '%s\n'
        '<p class="note">최저 공급가는 택배비를 뺀 공급가이며, 익명 코드는 그 최저가 견적의 공급사 코드입니다. '
        '배송 조건은 쌀수록 기본 수량 기준(대부분 1개)이고, 수량별 택배비·소비기한·결제조건은 쌀수록 메인에서 품목을 눌러 비교할 수 있습니다. '
        '가격·구성은 공급사 사정으로 바뀔 수 있습니다. 같은 공급사 수·견적 수면 최저 공급가가 낮은 순입니다.</p>\n'
        '<h2 class="sec">다른 카테고리 단가표</h2>\n%s\n'
        '</div></main>\n%s\n'
    ) % (site_header(), SITE, esc(c['cat']), esc(c['cat']), by(c['items']), by(c['quotes']), c['sups'],
         esc(intro), date, SITE, esc(c['cat']), SITE, esc(c['cat']),
         table_html(c['rows'], link_rows=False), cat_chips(others), site_footer())

    return page_shell(title, desc, url, CATALOG_CSS, body, category_jsonld(cat, c))


def build_home_static_block(cat):
    st = cat['stats']
    date = st['date']
    cat_links = '\n'.join(
        '    <a class="ss-cat" href="/catalog/%s.html">%s %s <b>%s</b></a>' % (
            esc(c['slug']), c['emoji'], esc(c['cat']), by(c['items']))
        for c in cat['categories']
    )
    return (
        '%s\n<!-- scripts/generate_seo_catalog.py 자동 생성 · 수동 편집 금지 -->\n'
        '<section id="seoStatic" class="seostatic" aria-label="쌀수록 B2B 식자재 단가 카탈로그 요약">\n'
        '  <h2>쌀수록 B2B 식자재 단가 카탈로그</h2>\n'
        '  <p class="ss-stats">공급사 <b>%d</b>곳 · <b>%s</b>개 품목 · <b>%s</b>개 실단가 견적 · 비교 가능 <b>%s</b>개 품목</p>\n'
        '  <p class="ss-lead">식자재 도매·위탁 셀러를 위한 품목별 공급가(택배비 제외)와 배송 조건, 비교 공급사 수를 정리한 카탈로그입니다. '
        '공급사 상호는 익명 코드로 표시됩니다. 기준일 %s.</p>\n'
        '  <nav class="ss-cats" aria-label="카테고리별 식자재 단가표">\n%s\n  </nav>\n'
        '  <h3>대표 품목 단가 요약 — 비교 공급사가 많은 순</h3>\n'
        '%s\n'
        '  <p class="ss-more"><a href="/catalog/">전체 품목 카탈로그 보기 →</a> · <a href="%s/join/">공급사 입점·단가표 등록 →</a></p>\n'
        '  <p class="ss-note">최저 공급가는 택배비를 뺀 공급가이며, 배송 조건은 쌀수록 기본 수량 기준입니다. '
        '가격·구성은 공급사 사정으로 바뀔 수 있어 최신 단가는 쌀수록 메인에서 확인하세요.</p>\n'
        '</section>\n'
        '<script>try{document.getElementById(\'seoStatic\').hidden=true;}catch(e){}</script>\n'
        '%s'
    ) % (M_BLOCK_S, st['suppliers'], by(st['items']), by(st['quotes']), by(st['comparable']), date,
         cat_links, table_html(cat['top_home'], link_rows=True), SITE, M_BLOCK_E)


def build_sitemap(cat):
    date = cat['stats']['date']
    urls = [('<loc>' + SITE + '/</loc>', date, 'daily', '1.0'),
            ('<loc>' + SITE + '/catalog/</loc>', date, 'daily', '0.9')]
    for c in cat['categories']:
        urls.append(('<loc>%s/catalog/%s.html</loc>' % (SITE, c['slug']), date, 'weekly', '0.8'))
    urls.append(('<loc>' + SITE + '/join/</loc>', JOIN_LASTMOD, 'monthly', '0.8'))
    urls.append(('<loc>' + SITE + '/privacy/</loc>', PRIVACY_LASTMOD, 'yearly', '0.3'))
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for loc, lastmod, freq, prio in urls:
        out.append('  <url>')
        out.append('    %s' % loc)
        out.append('    <lastmod>%s</lastmod>' % lastmod)
        out.append('    <changefreq>%s</changefreq>' % freq)
        out.append('    <priority>%s</priority>' % prio)
        out.append('  </url>')
    out.append('</urlset>')
    return '\n'.join(out) + '\n'


def rfc822(date_str, hour=9):
    """YYYY-MM-DD → RFC 822 pubDate (KST 오전 9시 기준)."""
    d = datetime.date.fromisoformat(date_str)
    dt = datetime.datetime(d.year, d.month, d.day, hour, 0, 0, tzinfo=KST)
    return email.utils.format_datetime(dt)


def build_rss(cat):
    """RSS 2.0 (/rss.xml) — sitemap 주요 페이지(메인 · /catalog/ · 카테고리 10개 · /join/)."""
    st = cat['stats']
    date = st['date']
    build_dt = rfc822(date)
    items = [
        (SITE + '/', '쌀수록 | B2B 식자재 단가 비교', date, HOME_DESC),
        (SITE + '/catalog/', 'B2B 식자재 단가 카탈로그 — 품목별 최저 공급가 비교 | 쌀수록', date, catalog_index_desc(st)),
    ]
    for c in cat['categories']:
        items.append(('%s/catalog/%s.html' % (SITE, c['slug']),
                      '%s 식자재 단가표 — 최저 공급가 비교 | 쌀수록' % c['cat'], date, category_desc(c)))
    items.append((SITE + '/join/', JOIN_TITLE, JOIN_LASTMOD, JOIN_DESC))
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">',
           '  <channel>',
           '    <title>%s</title>' % esc(RSS_TITLE),
           '    <link>%s/</link>' % SITE,
           '    <atom:link href="%s" rel="self" type="application/rss+xml"/>' % esc(RSS_URL),
           '    <description>%s</description>' % esc(RSS_DESC),
           '    <language>%s</language>' % esc(RSS_LANGUAGE),
           '    <lastBuildDate>%s</lastBuildDate>' % build_dt,
           '    <pubDate>%s</pubDate>' % build_dt,
           ]
    for link, title, d, desc in items:
        out.append('    <item>')
        out.append('      <title>%s</title>' % esc(title))
        out.append('      <link>%s</link>' % esc(link))
        out.append('      <guid isPermaLink="true">%s</guid>' % esc(link))
        out.append('      <pubDate>%s</pubDate>' % rfc822(d))
        out.append('      <description>%s</description>' % esc(desc))
        out.append('    </item>')
    out.append('  </channel>')
    out.append('</rss>')
    return '\n'.join(out) + '\n'


# ───────────────────────────── index.html 패치 ─────────────────────────────
def replace_or_insert_block(text, start_marker, end_marker, block, insert_before):
    """마커 블록이 있으면 교체, 없으면 insert_before 앞에 삽입."""
    pat = re.compile(re.escape(start_marker) + r'.*?' + re.escape(end_marker), re.S)
    if pat.search(text):
        return pat.sub(lambda m: block, text, count=1)
    idx = text.find(insert_before)
    if idx < 0:
        raise RuntimeError('삽입 위치를 찾지 못했습니다: %r' % insert_before[:60])
    return text[:idx] + block + '\n' + text[idx:]


def patch_index_html(text, cat):
    st = cat['stats']
    # 0) 홈 meta description · og:description (80자 이내)
    if len(HOME_DESC) > META_DESC_MAX:
        raise RuntimeError('HOME_DESC 가 %d자로 80자를 넘습니다.' % len(HOME_DESC))
    text, n1 = re.subn(r'<meta name="description" content="[^"]*">',
                       lambda m: '<meta name="description" content="%s">' % esc(HOME_DESC), text, count=1)
    og_desc = home_og_desc(st)
    if len(og_desc) > META_DESC_MAX:
        raise RuntimeError('OG 설명이 %d자로 80자를 넘습니다.' % len(og_desc))
    text, n2 = re.subn(r'<meta property="og:description" content="[^"]*">',
                       lambda m: '<meta property="og:description" content="%s">' % esc(og_desc), text, count=1)
    if n1 != 1 or n2 != 1:
        raise RuntimeError('홈 meta description / og:description 자리를 찾지 못했습니다. (%d, %d)' % (n1, n2))
    # 0-a) twitter:description — OG 설명과 같은 최신 숫자로 갱신 (없으면 twitter:card 뒤에 넣는다)
    tw_tag = '<meta name="twitter:description" content="%s">' % esc(og_desc)
    if '<meta name="twitter:description"' in text:
        text, n3 = re.subn(r'<meta name="twitter:description" content="[^"]*">', lambda m: tw_tag, text, count=1)
        if n3 != 1:
            raise RuntimeError('twitter:description 자리를 찾지 못했습니다.')
    else:
        tw_card = '<meta name="twitter:card" content="summary_large_image">'
        if tw_card not in text:
            raise RuntimeError('twitter:card 자리를 찾지 못했습니다.')
        text = text.replace(tw_card, tw_card + '\n' + tw_tag, 1)

    # 0-b) RSS 자동 발견 링크 — 없을 때만 canonical 바로 뒤에 넣는다 (멱등)
    rss_link = '<link rel="alternate" type="application/rss+xml" title="%s" href="%s">' % (esc(RSS_TITLE), esc(RSS_URL))
    if rss_link not in text:
        canon = '<link rel="canonical" href="%s/">' % SITE
        if canon not in text:
            raise RuntimeError('홈 canonical 링크를 찾지 못했습니다.')
        text = text.replace(canon, canon + '\n' + rss_link, 1)

    # 1) CSS
    css_block = M_CSS_S + '\n' + HOME_CSS.strip() + '\n' + M_CSS_E
    text = replace_or_insert_block(text, M_CSS_S, M_CSS_E, css_block, '</style>')

    # 2) JSON-LD (head)
    ld_block = M_JSONLD_S + '\n<script type="application/ld+json" id="seo-jsonld">' + home_jsonld(cat) + '</script>\n' + M_JSONLD_E
    text = replace_or_insert_block(text, M_JSONLD_S, M_JSONLD_E, ld_block, '</head>')

    # 2-b) Microsoft Clarity — head 안에 1회만 (이미 있으면 그대로 둔다)
    if CLARITY_MARK not in text:
        text = text.replace('</head>', CLARITY_SNIPPET + '\n</head>', 1)

    # 3) 정적 요약 섹션 (main 끝)
    blk = build_home_static_block(cat)
    text = replace_or_insert_block(text, M_BLOCK_S, M_BLOCK_E, blk, '</main>')

    # 4) 초기 HTML 숫자 (JS 가 로드되면 paintHero·paintBuyerList 가 같은 값으로 다시 채운다)
    def set_b(txt, el_id, val):
        pat = re.compile(r'(<b id="' + re.escape(el_id) + r'">)[^<]*(</b>)')
        new, n = pat.subn(lambda m: m.group(1) + val + m.group(2), txt, count=1)
        if n != 1:
            raise RuntimeError('초기 숫자 자리(%s)를 찾지 못했습니다.' % el_id)
        return new

    text = set_b(text, 'heroSup', by(st['suppliers']))
    text = set_b(text, 'heroMin', by(st['hero_min']))
    text = set_b(text, 'heroFree', by(st['hero_free']))
    text = set_b(text, 'sumCount', by(st['items']))
    text = set_b(text, 'stItems', by(st['items']))
    text = set_b(text, 'stDp', by(st['dp']))
    text = set_b(text, 'stClear', by(st['deal']))
    text = set_b(text, 'stReal', by(st['quotes']))

    # 요약바: 모든 견적이 실단가면 한 칸으로 합친다 (JS 와 같은 표기)
    quotes_wrap = '<span id="stQuotesWrap"><b id="stQuotes">%s</b>개 실단가 견적</span>' % by(st['quotes'])
    text, n = re.subn(r'<span id="stQuotesWrap">.*?</span>', lambda m: quotes_wrap, text, count=1)
    if n != 1:
        raise RuntimeError('stQuotesWrap 을 찾지 못했습니다.')
    text, n = re.subn(r'<span id="stRealWrap"(?: hidden)?>', '<span id="stRealWrap" hidden>', text, count=1)
    if n != 1:
        raise RuntimeError('stRealWrap 을 찾지 못했습니다.')

    # 기준일
    text, n = re.subn(r'(<span class="mono" id="stDate">)[^<]*(</span>)',
                      lambda m: m.group(1) + '기준 ' + st['date_dot'] + m.group(2), text, count=1)
    if n != 1:
        raise RuntimeError('stDate 를 찾지 못했습니다.')

    # 카테고리 칩·행사·특가·임박·단기·1,000원 이하 칩 초기 숫자 (JS paintCatChips·paintDealStrip·paintCheapChip 과 같은 값)
    has_promo = ' has' if st['promo_items'] else ''
    pat = re.compile(r'(<button type="button" class="tchip promochip)( has)?(" data-cat="__promo"[^>]*>)[^<]*<b class="catn">[^<]*</b>(</button>)')
    text, n = pat.subn(lambda m: m.group(1) + has_promo + m.group(3) + '🔥 행사·특가 <b class="catn">%s</b>' % by(st['promo_items']) + m.group(4), text, count=1)
    if n != 1:
        raise RuntimeError('행사·특가 카테고리 칩을 찾지 못했습니다.')
    has_short = ' has' if st['short_items'] else ''
    pat = re.compile(r'(<button type="button" class="tchip shortchip)( has)?(" data-cat="__short"[^>]*>)[^<]*<b class="catn">[^<]*</b>(</button>)')
    text, n = pat.subn(lambda m: m.group(1) + has_short + m.group(3) + '⏰ 임박·단기 <b class="catn">%s</b>' % by(st['short_items']) + m.group(4), text, count=1)
    if n != 1:
        raise RuntimeError('임박·단기 카테고리 칩을 찾지 못했습니다.')
    pat = re.compile(r'(<button type="button" class="tchip" data-cat="전체" aria-pressed="true">)전체(?: <b class="catn">[^<]*</b>)?(</button>)')
    text, n = pat.subn(lambda m: m.group(1) + '전체 <b class="catn">%s</b>' % by(st['items']) + m.group(2), text, count=1)
    if n != 1:
        raise RuntimeError('전체 카테고리 칩을 찾지 못했습니다.')
    for cat_name, cnt in st['cat_counts'].items():
        pat = re.compile(r'(<button type="button" class="tchip" data-cat="' + re.escape(cat_name) +
                         r'" aria-pressed="false">)' + re.escape(cat_name) + r'(?: <b class="catn">[^<]*</b>)?(</button>)')
        text, n = pat.subn(lambda m: m.group(1) + esc(cat_name) + ' <b class="catn">%s</b>' % by(cnt) + m.group(2), text, count=1)
        if n != 1:
            raise RuntimeError('카테고리 칩(%s)을 찾지 못했습니다.' % cat_name)
    text, n = re.subn(r'(<b id="cheapN">)[^<]*(</b>)',
                      lambda m: m.group(1) + by(st['cheap']) + m.group(2), text, count=1)
    if n != 1:
        raise RuntimeError('cheapN 을 찾지 못했습니다.')
    text, n = re.subn(r'(<em id="dealCount">)[^<]*(</em>)',
                      lambda m: m.group(1) + by(st['deal']) + m.group(2), text, count=1)
    if n != 1:
        raise RuntimeError('dealCount 를 찾지 못했습니다.')
    return text


# ───────────────────────────── 자가 검사 ─────────────────────────────
def scan_forbidden(text):
    hits = []
    for f in FORBIDDEN_LITERALS:
        if f in text:
            hits.append('%s x%d' % (f, text.count(f)))
    for m in EMAIL_RE.finditer(text):
        if m.group(0) not in PUBLIC_EMAILS:
            hits.append('email:' + m.group(0))
    for m in PHONE_RE.finditer(text):
        hits.append('phone:' + m.group(0))
    return hits


def main():
    ap = argparse.ArgumentParser(description='쌀수록 정적 SEO 카탈로그 생성기')
    ap.add_argument('--repo-root', default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    args = ap.parse_args()
    repo_root = os.path.abspath(args.repo_root)

    now_kst = datetime.datetime.now(KST)
    today = now_kst.date()
    base, anon = read_supa_cfg(repo_root)
    print('[1/5] Supabase 공개 데이터 읽기:', base)
    quotes = fetch_all(base, anon, 'quotes_public', '*', 'id')
    products = fetch_all(base, anon, 'products', 'id,cat,name,unit,specs', 'id')
    print('    quotes_public %d행 · products %d행' % (len(quotes), len(products)))
    try:
        reviews = fetch_all(base, anon, 'reviews_public',
                            'id, quote_id, supplier_label, score, lead_days, cs_ok, text, buyer_label, created_at',
                            'created_at')
    except Exception as e:   # 구매평은 없거나 실패해도 스냅샷 생성은 계속
        print('    reviews_public 읽기 실패(무시):', e)
        reviews = []
    print('    reviews_public %d행' % len(reviews))

    cat = build_catalog(products, quotes, today)
    st = cat['stats']
    print('[2/5] 집계: 공급사 %d곳 · %s품목 · %s견적 · 비교가능 %s · 최저 %s원 · 무료배송 %s · 임박 %s · 행사특가 품목 %s · 임박단기 품목 %s · 상세페이지 %s' % (
        st['suppliers'], by(st['items']), by(st['quotes']), by(st['comparable']), by(st['hero_min']),
        by(st['hero_free']), by(st['deal']), by(st['promo_items']), by(st['short_items']), by(st['dp'])))

    # ── 파일 쓰기 전에 메모리에서 먼저 만들고 검사한다 ──
    with open(os.path.join(repo_root, 'index.html'), encoding='utf-8') as f:
        home_old = f.read()
    home_new = patch_index_html(home_old, cat)
    pages = {'catalog/index.html': build_catalog_index(cat)}
    for c in cat['categories']:
        pages['catalog/%s.html' % c['slug']] = build_category_page(cat, c)
    sitemap = build_sitemap(cat)
    rss = build_rss(cat)

    # 고속 부팅용 슬림 스냅샷 (/data/catalog.json) — index.html 이 첫 화면을 바로 그릴 때 쓴다
    snap = build_snapshot(products, quotes, reviews, cat, now_kst)
    snap_text = json.dumps(snap, ensure_ascii=False, separators=(',', ':'))

    # 자가 검사 0 — meta description 길이(네이버 '페이지 설명' 경고 기준 80자 이내, 권장 55~72자)
    errors = []
    desc_lens = []
    for name, content in pages.items():
        m = re.search(r'<meta name="description" content="([^"]*)">', content)
        if not m:
            errors.append('%s → meta description 없음' % name)
            continue
        d = html.unescape(m.group(1))
        desc_lens.append((name, len(d), d))
        if len(d) > META_DESC_MAX:
            errors.append('%s → description %d자 (80자 초과)' % (name, len(d)))
    desc_lens.append(('index.html', len(HOME_DESC), HOME_DESC))
    if len(HOME_DESC) > META_DESC_MAX:
        errors.append('index.html → description %d자 (80자 초과)' % len(HOME_DESC))

    # 자가 검사 0-b — 스냅샷 건수 (총계와 같아야 한다)
    if snap['stats']['items'] != st['items'] or snap['stats']['quotes'] != st['quotes']:
        errors.append('catalog.json 건수 불일치: items %d/%d · quotes %d/%d' % (
            snap['stats']['items'], st['items'], snap['stats']['quotes'], st['quotes']))

    # 자가 검사 1 — 생성 파일 전체(카탈로그·sitemap·rss·스냅샷 JSON)
    for name, content in list(pages.items()) + [('sitemap.xml', sitemap), ('rss.xml', rss), (SNAP_URL_PATH, snap_text)]:
        hits = scan_forbidden(content)
        if hits:
            errors.append('%s → %s' % (name, ', '.join(sorted(set(hits)))))
    # 자가 검사 1-b — rss.xml XML 문법
    try:
        root = ET.fromstring(rss)
        if root.find('channel') is None or len(root.findall('channel/item')) != 2 + len(cat['categories']) + 1:
            errors.append('rss.xml → channel/item 구조 이상')
    except ET.ParseError as e:
        errors.append('rss.xml → XML 문법 오류: %s' % e)
    # 자가 검사 2 — index.html 에 새로 넣은 조각(정적 섹션 + JSON-LD + CSS)
    for label, pat in [('home:seoStatic', M_BLOCK_S + '.*?' + M_BLOCK_E),
                       ('home:jsonld', M_JSONLD_S + '.*?' + M_JSONLD_E),
                       ('home:css', re.escape(M_CSS_S) + '.*?' + re.escape(M_CSS_E))]:
        m = re.search(pat, home_new, re.S)
        if not m:
            errors.append('%s 블록 없음' % label)
            continue
        hits = scan_forbidden(m.group(0))
        if hits:
            errors.append('%s → %s' % (label, ', '.join(sorted(set(hits)))))
    if errors:
        print('!! 자가 검사 실패 — 파일을 쓰지 않습니다.')
        for e in errors:
            print('   -', e)
        sys.exit(1)

    # index.html 기존 내용의 금지어 개수는 늘어나면 안 된다 (기존 앱 UI 코드는 손대지 않음)
    for f in FORBIDDEN_LITERALS:
        before, after = home_old.count(f), home_new.count(f)
        if after > before:
            print('!! index.html 에 금지어 %r 가 늘어났습니다 (%d → %d) — 중단' % (f, before, after))
            sys.exit(1)

    print('[3/5] 파일 쓰기:', os.path.join(repo_root, 'catalog'))
    os.makedirs(os.path.join(repo_root, 'catalog'), exist_ok=True)
    for name, content in pages.items():
        with open(os.path.join(repo_root, name), 'w', encoding='utf-8') as f:
            f.write(content)
        print('    %-32s %6.1f KB' % (name, len(content.encode('utf-8')) / 1024))
    with open(os.path.join(repo_root, 'sitemap.xml'), 'w', encoding='utf-8') as f:
        f.write(sitemap)
    with open(os.path.join(repo_root, 'rss.xml'), 'w', encoding='utf-8') as f:
        f.write(rss)
    print('    rss.xml                          %6.1f KB (item %d개)' % (
        len(rss.encode('utf-8')) / 1024, rss.count('<item>')))
    data_dir = os.path.join(repo_root, 'data')
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(repo_root, SNAP_URL_PATH), 'w', encoding='utf-8') as f:
        f.write(snap_text)
    print('    %-32s %6.1f KB (품목 %d · 견적 %d · note 슬림화)' % (
        SNAP_URL_PATH, len(snap_text.encode('utf-8')) / 1024, snap['stats']['items'], snap['stats']['quotes']))
    with open(os.path.join(repo_root, 'index.html'), 'w', encoding='utf-8') as f:
        f.write(home_new)
    print('    sitemap.xml                      %6.1f KB' % (len(sitemap.encode('utf-8')) / 1024))
    print('    index.html                       %6.1f KB (정적 SEO 보강 포함)' % (len(home_new.encode('utf-8')) / 1024))

    print('[4/5] 자가 검사 통과 — 생성 파일 금지어 0건 (익명 코드 %d종)' % len(set(r['code'] for r in cat['rows'])))
    print('    meta description 길이 (80자 이내):')
    for name, ln, d in desc_lens:
        print('      %-28s %2d자  %s' % (name, ln, d))
    print('[5/5] 완료: %d개 카테고리 · %d개 품목 · 기준일 %s' % (len(cat['categories']), len(cat['rows']), st['date']))


if __name__ == '__main__':
    main()
