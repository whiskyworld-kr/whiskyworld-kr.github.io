#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WW-SSOT-20261224 공용 라이브러리
- 베이스라인 HTML(index.html / data/detail_embed.html)에서 인라인 데이터 블록 파싱
- 사이트 JS(detail_embed.html)의 유효 최저가 규칙을 파이썬으로 이식
  (groupOf / parsePeriodRange / isSoldOutRow / isEventEndedRow / saleRows / effectiveBestRow /
   wwSourceType / wwRowConditional / wwApplyTwoTier)
"""
import json
import re
import datetime

# ─────────────────────────────── 기준 상수 ───────────────────────────────
BASELINE_COMMIT = "43c217a"
BASELINE_FULL = "43c217a5b25ebf82a0ba64d0b93cdd09f96dc5e9"
AS_OF = "2026-12-24"          # 베이스라인 asOf (index.html SEONGJI.asOf / wiwi meta.as_of)
TOP_WINDOW = 120              # detail_embed.html var TOP_WINDOW = 120

HIDE_BRANCH_BRANDS = [
    "코스트코", "이마트", "트레이더스", "롯데마트", "롯데슈퍼",
    "홈플러스", "우성그린마트", "우성식자재마트",
]

CVS_BRANDS = ["CU", "GS25", "세븐일레븐"]

# detail_embed.html var BRANDS (판매처 표시용 브랜드 목록)
DETAIL_BRANDS = [
    "이마트 에브리데이", "트레이더스", "롯데마트 보틀벙커", "가나주류백화점", "주류상회Be",
    "우성그린마트", "조양마트", "신동백마트", "푸르네마트", "가양상회", "동부마트", "안산마트",
    "코스트코", "이마트", "롯데마트", "롯데슈퍼", "홈플러스", "현대아울렛", "현대백화점", "갤러리아 명품관", "와마트", "오크 앤 몰트",
    "데일리샷", "와인앤모어", "보틀벙커", "세계주류마켓", "스타보틀", "블루하우스",
    "골컴스피리츠", "아라바틀샵", "CU", "GS25", "세븐일레븐", "리쿼샵", "위스키 카운티",
    "부천ab", "AS 수지", "몰트앤캐스크", "보틀즈", "와도시",
]
GENERIC_REF_BRANDS = ["대형마트", "국내 판매처", "국내", "시중", "기사", "언론", "해외직구"]

# 추가 브랜드(ITEMS 채널·셀러, SEONGJI 매장명에서 추출)
EXTRA_BRANDS = [
    "모닝마트", "모닝와인", "지오마트", "마포글로벌마트", "소비자마트", "남대문주류상가",
    "마켓베스트바이", "아롬상회", "행복상회", "병운할인마트", "위스키파크", "진로마트",
    "태전마트", "홈마트", "안산마트", "우성식자재마트", "바틀샵", "재래시장", "기타",
    "위스키월드", "데일리샷 파트너 매장", "가자주류", "바틀앤코르크", "국밥쟁이",
    "위스키 카운티", "알코홀릭 드링크", "보틀하우스", "더 몰트샵", "고든 앤 맥페일",
    "오크 앤 몰트",
]

# 청주페이 bf 배지 금지 토큰 (×0.92 자동 재계산 방지)
CHEONGJU_PAY_FORBIDDEN_RE = re.compile(r"청주페이|지역화폐|local", re.I)

WW_APP_RE = re.compile(
    r"(데일리샷\s*(공개 상품|상품 페이지|판매처 가격비교|앱|스마트오더|최저가|헤이위스키|BLACK)"
    r"|우리동네GS|포켓CU|세븐앱|와인25플러스\s*앱|주류상회Be\s*앱|이마트\s*앱|CU\s*앱|GS25\s*앱)"
)
WW_OFFICIAL_HOSTS = set(
    "dailyshot.co open.dailyshot.co emile.emarteveryday.co.kr m.gsshop.com www.gsshop.com "
    "gsshop.com wine25plus.com www.wine25plus.com emart.ssg.com ssg.com www.ssg.com "
    "costco.co.kr www.costco.co.kr hanacard.co.kr m.hanacard.co.kr dayforyou.com "
    "lotteon.com www.lotteon.com lottemart.com whiskeypark.co.kr www.whiskeypark.co.kr "
    "pocketcu.co.kr www.pocketcu.co.kr cu.bgfretail.com gs25.gsretail.com woodongs.com "
    "www.woodongs.com 7-eleven.co.kr www.7-eleven.co.kr emart.com www.emart.com eapp.emart.com".split()
)
WW_COMMUNITY_HOST_RE = re.compile(
    r"(cafe\.naver\.com|blog\.naver\.com|tistory\.com|daangn\.com|dcinside\.com|instagram\.com|"
    r"youtube\.com|youtu\.be|spemer\.com|alcoholicview\.co\.kr|soolhanjan\.com|dramlab\.kr|"
    r"whiskywatch\.co\.kr|kaja2002\.kr|whiskyhot\.com|matjibroad|singlemaltmaker|hapapablog|"
    r"wadossi|hotdeal|ppomppu|caskbycask|eomisae)", re.I
)
WW_STORE_MEASURE_RE = re.compile(
    r"(실측|매대\s?태그|매장\s?태그|매장\s?사진|매장\s?영상|매장\s?방문|매대\s?확인|매대\s?사진|"
    r"가격표\s?확인|가격표\s?사진|현장\s?확인)"
)
DUTY_FREE_RE = re.compile(r"면세점|신라면세|롯데면세|신세계면세|현대면세|duty\s*free", re.I)

GROUP_SHOP_BRANDS = (
    "주류상회Be|우성그린마트|우성식자재마트|조양마트|동부마트|안산마트|가나주류백화점|리쿼샵|"
    "와인앤모어|스타보틀|블루하우스|골컴스피리츠|아라바틀샵|보틀벙커|세계주류마켓|신동백마트|"
    "푸르네마트|가양상회|모닝마트|지오마트|마포글로벌마트|소비자마트|남대문주류상가|"
    "마켓베스트바이|아롬상회|행복상회|병운할인마트|위스키파크|위스키 카운티|부천ab|AS 수지|"
    "몰트앤캐스크|보틀즈|와마트|오크 앤 몰트"
)


# ─────────────────────────────── 날짜 유틸 ───────────────────────────────
def parse_date(s):
    """detail_embed.html parseDate() 이식"""
    m = re.match(r"^(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?", str(s or ""))
    if not m:
        return datetime.date(2024, 1, 1)
    try:
        return datetime.date(int(m.group(1)), int(m.group(2) or 1), int(m.group(3) or 1))
    except ValueError:
        return datetime.date(2024, 1, 1)


def days_since(s, as_of=AS_OF):
    return max(0, (parse_date(as_of) - parse_date(s)).days)


# ─────────────────────────── detail_embed JS 이식 ───────────────────────────
def group_of(channel):
    c = channel or ""
    if re.match(r"^(CU|GS25|세븐일레븐)", c):
        return "cvs"
    if re.match(r"^데일리샷", c) and re.search(r"(CU|GS25|와인25|세븐일레븐|포켓CU)", c):
        return "cvs"
    if re.match(r"^데일리샷", c):
        return "dailyshot"
    if re.match(r"^(코스트코|트레이더스|이마트|롯데마트|롯데온|롯데슈퍼|홈플러스|현대아울렛|현대백화점|갤러리아|대형마트)", c):
        return "mart"
    if re.match(r"^(" + GROUP_SHOP_BRANDS + r")", c):
        return "shop"
    return "ref"


def parse_period_range(txt, as_of=AS_OF):
    """detail_embed.html parsePeriodRange() 이식. 반환: {'dday':int,'ended':bool} 또는 None"""
    txt = str(txt or "")
    y = int(str(as_of)[:4]) or 2026
    nowd = parse_date(as_of)
    ey = y
    sm = sd = em = ed = None
    m = re.search(
        r"(\d{4})[-.](\d{1,2})[-.](\d{1,2})\s*~\s*(?:(\d{4})[-.])?(\d{1,2})[-.](\d{1,2})", txt
    )
    if m:
        ey = int(m.group(4)) if m.group(4) else y
        sm, sd, em, ed = int(m.group(2)), int(m.group(3)), int(m.group(5)), int(m.group(6))
        if not m.group(4) and em < sm:
            ey = y + 1
    else:
        m = re.search(r"(\d{1,2})/(\d{1,2})\s*~\s*(\d{1,2})/(\d{1,2})", txt)
        if m:
            sm, sd, em, ed = (int(x) for x in m.groups())
        else:
            m = re.search(r"(\d{1,2})/(\d{1,2})\s*~\s*(\d{1,2})(?!\d)", txt)
            if not m:
                return None
            sm, sd, em, ed = int(m.group(1)), int(m.group(2)), int(m.group(1)), int(m.group(3))
            if ed < sd:
                em = sm + 1
    if em < sm:
        ey = y + 1
    try:
        end = datetime.date(ey, em, ed)
    except ValueError:
        return None
    if abs((end - nowd).days) > 120 * 86400 // 86400:
        return None
    dday = (end - nowd).days
    return {"endText": f"{em}/{ed}", "dday": dday, "ended": dday < 0}


def parse_event_range(txt, as_of=AS_OF):
    """행사 기간 문자열에서 (start, end) YYYY-MM-DD 추출 (기간 미표기·2026년만 표기 포함)"""
    txt = str(txt or "")
    m = re.search(r"(\d{4})[-.](\d{1,2})[-.](\d{1,2})\s*~\s*(?:(\d{4})[-.])?(\d{1,2})[-.](\d{1,2})", txt)
    if m:
        y1, m1, d1 = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y2 = int(m.group(4)) if m.group(4) else y1
        m2, d2 = int(m.group(5)), int(m.group(6))
        if not m.group(4) and m2 < m1:
            y2 = y1 + 1
        try:
            return (datetime.date(y1, m1, d1).isoformat(), datetime.date(y2, m2, d2).isoformat())
        except ValueError:
            return (None, None)
    m = re.search(r"(\d{1,2})/(\d{1,2})\s*~\s*(\d{1,2})/(\d{1,2})", txt)
    if m:
        y = int(str(as_of)[:4]) or 2026
        m1, d1, m2, d2 = (int(x) for x in m.groups())
        if m2 < m1:
            y2 = y + 1
        else:
            y2 = y
        try:
            return (datetime.date(y, m1, d1).isoformat(), datetime.date(y2, m2, d2).isoformat())
        except ValueError:
            return (None, None)
    return (None, None)


def is_sold_out_row(r):
    if not r:
        return False
    if r.get("soldOut") is True:
        return True
    k = str(r.get("kind") or "").strip()
    if re.match(r"^(품절|단종|일시품절|품절가)$", k):
        return True
    if re.match(r"^(품절\s?확인|단종)", k):
        return True
    return False


def is_event_ended_row(r, as_of=AS_OF):
    if not r:
        return False
    pr = parse_period_range(r.get("note") or "", as_of)
    return bool(pr and pr["ended"])


def host_of(url):
    m = re.match(r"^https?://([^/?#]+)", str(url or ""), re.I)
    return m.group(1).lower() if m else ""


def source_type(r):
    """detail_embed.html wwSourceType() 이식"""
    if not r:
        return "unknown"
    if r.get("price_badge") == "공식 확인가":
        return "official"
    src = str(r.get("source") or "")
    url = str(r.get("source_url") or "")
    ch = str(r.get("channel") or "")
    kind = str(r.get("kind") or "")
    note = str(r.get("note") or "")
    host = host_of(url)
    allx = " ".join([src, kind, note, ch])
    if host and re.search(r"(^|\.)dailyshot\.co$", host):
        return "app"
    if WW_APP_RE.search(allx):
        return "app"
    if host and host in WW_OFFICIAL_HOSTS:
        return "official"
    if re.search(r"공식\s*(계정|사이트|몰|소식)", src):
        return "official"
    if host and WW_COMMUNITY_HOST_RE.search(host):
        if WW_STORE_MEASURE_RE.search(allx):
            return "store"
        return "cafe"
    if WW_STORE_MEASURE_RE.search(allx):
        return "store"
    if "공식" in src:
        return "official"
    if "앱" in allx:
        return "app"
    return "unknown"


def row_conditional(r):
    """detail_embed.html wwRowConditional() 이식"""
    if not r:
        return False
    if r.get("benefitPct") is not None or r.get("origPrice") is not None:
        return True
    t = " ".join(
        str(x or "")
        for x in [r.get("kind"), r.get("benefitTag"), r.get("benefitCond"), r.get("bcond"),
                  r.get("note"), r.get("period")]
    )
    return bool(re.search(
        r"(캐시백|온누리|지역화폐|상품권|신세계포인트|L\.?POINT|네이버페이|N페이|페이백|카드\s?할인|"
        r"카드행사|청구할인|쿠폰|멤버십\s?할인|BLACK\s?멤버십|행사카드)", t))


def is_duty_free_row(r):
    return bool(DUTY_FREE_RE.search(" ".join(
        str(x or "") for x in [r.get("channel"), r.get("source_url"), r.get("product"), r.get("source")]
    )))


def sale_rows(whisky, as_of=AS_OF):
    """detail_embed.html saleRows() 이식 — 면세·ref·품절·행사종료 제외 (WW-ADSENSE-AUDIT-EXEC-20261226: exclude_from_best 플래그 행도 제외)"""
    out = []
    for r in whisky.get("price_history", []) or []:
        if r.get("exclude_from_best"):
            continue
        if group_of(r.get("channel")) == "ref":
            continue
        if r.get("price") is None:
            continue
        if is_sold_out_row(r) or is_event_ended_row(r, as_of):
            continue
        if is_duty_free_row(r):
            continue
        out.append(r)
    return out


FRESH_WINDOW = 30  # WW-AZ-AUDIT-FIX-20261226 F-02: 30일 초과 경과 행은 대표 확인 최저가에서 분리


def is_past_kind_row(r):
    """과거 시세 kind/출처 행 여부(detail_embed.html isPastKindRow 이식)"""
    if not r:
        return False
    if str(r.get("kind") or "").strip() == "과거 시세":
        return True
    return "과거 시세 히스토리" in str(r.get("source") or "")


def is_full_date_str(d):
    return bool(re.match(r"^\d{4}-\d{1,2}-\d{1,2}", str(d or "").strip()))


def is_stale_price_row(r, as_of=AS_OF):
    """WW-AZ-AUDIT-FIX-20261226 F-02: 과거 시세 · 월 단위 날짜 · 30일 초과 경과 → 대표 최저가 풀 제외"""
    if not r:
        return True
    if is_past_kind_row(r):
        return True
    if not is_full_date_str(r.get("date")):
        return True
    return days_since(r.get("date"), as_of) > FRESH_WINDOW


def effective_best_row(whisky, as_of=AS_OF):
    """detail_embed.html effectiveBestRow(w) 이식 (SYNC-002 / c386910 120일 가드 + 20261226 F-02 활성 기준)"""
    allr = [r for r in sale_rows(whisky, as_of) if r.get("price") is not None]
    active = [r for r in allr if not is_stale_price_row(r, as_of)]
    recent = [r for r in allr if days_since(r.get("date"), as_of) <= TOP_WINDOW
              and not is_past_kind_row(r) and is_full_date_str(r.get("date"))]
    pool = active if active else (recent if recent else allr)
    if pool:
        mp = min(r["price"] for r in pool)
        cands = [r for r in pool if r["price"] == mp]
        return sorted(cands, key=lambda r: str(r.get("date") or ""), reverse=True)[0]
    cb = whisky.get("current_best")
    if cb and cb.get("price") is not None and not is_sold_out_row(cb) and not is_event_ended_row(cb, as_of):
        return cb
    return cb


def two_tier_header_row(whisky, as_of=AS_OF):
    """detail_embed.html wwApplyTwoTier() 이식 — 런타임 상세 헤더(1단 일반 최저가)"""
    rows = sale_rows(whisky, as_of)
    recent = [r for r in rows if r.get("price") is not None and not is_sold_out_row(r)
              and days_since(r.get("date"), as_of) <= TOP_WINDOW]
    if not recent:
        return whisky.get("current_best")
    main, rep = [], []
    for r in recent:
        t = source_type(r)
        cond = row_conditional(r)
        if t in ("official", "app", "store") and not cond:
            main.append(r)
        else:
            rep.append(r)
    if not main:
        return whisky.get("current_best")
    mp = min(r["price"] for r in main)
    cands = [r for r in main if r["price"] == mp]
    return sorted(cands, key=lambda r: str(r.get("date") or ""), reverse=True)[0]


# ───────────────────────────── 텍스트 정규화 ─────────────────────────────
NAME_ALIASES = [("스코시아", "스코샤"), ("맥켈란", "맥캘란"), ("글랜", "글렌"), ("아드백", "아드벡")]


def norm_name(x):
    x = str(x or "").lower()
    for a, b in NAME_ALIASES:
        x = x.replace(a, b)
    x = re.sub(r"\([^)]*\)", "", x)
    x = re.sub(r"[^0-9a-z가-힣]", "", x)
    return x


def parse_volume(text):
    """문자열에서 ml 용량 추출 (1L=1000). 없으면 None"""
    m = re.search(r"(\d+(?:\.\d+)?)\s*(ml|l)(?![a-z])", str(text or ""), re.I)
    if not m:
        return None
    v = float(m.group(1)) * (1000 if m.group(2).lower() == "l" else 1)
    return int(round(v))


def strip_volume(text):
    return re.sub(r"\s*\d+(?:\.\d+)?\s*(?:ml|ML|Ml|mL|L)\b", "", str(text or "")).strip()


def parse_abv(text):
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", str(text or ""))
    return float(m.group(1)) if m else None


# ─────────────────────────── 베이스라인 블록 파서 ───────────────────────────
def _grab_dec(src, name):
    dec = json.JSONDecoder()
    m = re.search(r"(?:const|let|var)\s+" + re.escape(name) + r"\s*=\s*", src)
    if not m:
        return None
    obj, _ = dec.raw_decode(src, m.end())
    return obj


def load_index_data(index_html):
    """index.html 인라인 데이터 파싱"""
    return {
        "BOTTLES": _grab_dec(index_html, "BOTTLES"),
        "ITEMS": _grab_dec(index_html, "ITEMS"),
        "DETAIL_IDS": _grab_dec(index_html, "DETAIL_IDS"),
        "DETAIL_CHANNEL_COUNT": _grab_dec(index_html, "DETAIL_CHANNEL_COUNT"),
        "REGION_BY_PID": _grab_dec(index_html, "REGION_BY_PID"),
        "SEONGJI": _grab_dec(index_html, "SEONGJI"),
        "NEWS": _grab_dec(index_html, "NEWS"),
    }


def _grab_json_script(detail_html, script_id):
    m = re.search(
        r'<script[^>]*id="' + re.escape(script_id) + r'"[^>]*>(.*?)</script>', detail_html, re.S
    )
    if not m:
        return None
    return json.loads(m.group(1))


def load_detail_data(detail_html):
    """detail_embed.html 인라인 데이터 파싱"""
    return {
        "wiwi": _grab_json_script(detail_html, "wiwi-data"),
        "store_data": _grab_json_script(detail_html, "wiwi-store-data"),
        "coords": _grab_json_script(detail_html, "wiwi-coords-data"),
        "bottom_picks": _grab_json_script(detail_html, "wiwi-bottom-picks"),
    }


# ─────────────────────── 블록 치환(빌더 공용) ───────────────────────
def dump_compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def dump_spaced(obj):
    return json.dumps(obj, ensure_ascii=False)


def replace_const_block(html, name, literal):
    """`const NAME = <json>;` 블록을 교체하고 (html, 원본객체) 반환 — JSON 문자열 안의 ';'에 안전"""
    m = re.search(r"(?:const|let|var)\s+" + re.escape(name) + r"\s*=\s*", html)
    if not m:
        raise ValueError(f"block not found: const {name} = ...;")
    start = m.end()
    obj, end = json.JSONDecoder().raw_decode(html, start)
    # 원본의 ';'는 건드리지 않고 JSON 부분만 교체
    new = html[:start] + literal + html[end:]
    return new, obj


def replace_two_consts_on_line(html, name1, lit1, name2, lit2):
    """한 줄에 붙은 두 블록(`const BOTTLES = {...};const ITEMS = [...];`) 교체"""
    html, obj1 = replace_const_block(html, name1, lit1)
    html, obj2 = replace_const_block(html, name2, lit2)
    return html, (obj1, obj2)


def replace_json_script(html, script_id, literal):
    m = re.search(r'<script[^>]*\bid="' + re.escape(script_id) + r'"[^>]*>', html)
    if not m:
        raise ValueError(f"script block not found: {script_id}")
    start = m.end()
    end = html.find("</script>", start)
    if end < 0:
        raise ValueError(f"script close not found: {script_id}")
    obj = json.loads(html[start:end])
    return html[:start] + literal + html[end:], obj
