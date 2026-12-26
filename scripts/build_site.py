#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WW-SSOT-20261224 Phase 2 프로토타입 — 단일 빌더 + 자동 QA 게이트.

  products.json / stores.json / offers.json / news.json  (data-dir)
        ↓  build_site.py
  index.html + data/detail_embed.html 의 인라인 데이터 블록 재생성
  (BOTTLES·ITEMS·DETAIL_IDS·DETAIL_CHANNEL_COUNT·REGION_BY_PID·SEONGJI·NEWS /
   wiwi-data·wiwi-store-data·wiwi-coords-data)

usage:
  python3 scripts/build_site.py \
     --data-dir /workspace/ww_ssot/data \
     --template-dir /workspace/ww_ssot/baseline \
     --out-dir /workspace/ww_ssot/build_test \
     --baseline-dir /workspace/ww_ssot/baseline \
     --report /workspace/ww_ssot/build_test/build_report.json

- 라이브(work_deploy_ww)에는 쓰지 않는다. out-dir 로만 출력한다.
- QA 차단(ERROR)이 하나라도 있으면 exit code 1.
- node 가 있으면 `node --check`, 없으면 esprima 로 인라인 JS 구문 검사.
"""
import argparse
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wwlib as W  # noqa: E402

SCHEMA = "ww-ssot/build/1"


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ═══════════════════════════════════════════════════════════════════════════
# 블록 재생성 (JSON → 인라인 데이터)
# ═══════════════════════════════════════════════════════════════════════════
def rebuild_bottles(products_doc):
    pby = {p["id"]: p for p in products_doc["products"]}
    out = {}
    for pid in products_doc["index_orders"]["bottles"]:
        p = pby.get(pid)
        if p is None:
            raise ValueError(f"BOTTLES pid not in products: {pid}")
        out[pid] = p["img"] or ""
    return out


def rebuild_items(offers_doc, products_doc):
    """offers(source=items) → index.html ITEMS 배열 (원본 키 순서 유지, 가격·날짜는 offers에서 주입)"""
    pby = {p["id"]: p for p in products_doc["products"]}
    # WW-ADSENSE-AUDIT-EXEC-20261226 (ADS-002): 대표 최저가 이상값으로 플래그된 행(exclude_from_best)은
    # ITEMS 목록에서도 제외(레코드는 offers.json에 원본 보존, 플래그 해제 시 복원).
    items_offers = sorted((o for o in offers_doc["offers"] if o["source"] == "items" and not o.get("exclude_from_best")), key=lambda o: o["seq"])
    rows = []
    for o in items_offers:
        if o["product_id"] not in pby:
            raise ValueError(f"ITEMS offer FK broken: {o['offer_id']} -> {o['product_id']}")
        row = dict(o["ui"])            # 원본 키 순서 보존
        row["pid"] = o["product_id"]
        if o.get("sale_price") is not None:
            row["price"] = o["sale_price"]
        if o.get("checked_at") is not None and "date" in row:
            row["date"] = o["checked_at"]
        if "sourceUrl" in row:
            row["sourceUrl"] = o.get("source_url")
        if "orig" in row:
            row["orig"] = o.get("list_price")
        if "vol" in row and o.get("volume_ml") is not None:
            row["vol"] = o["volume_ml"]
        if "bcond" in row:
            row["bcond"] = o.get("condition")
        if "tags" in row and o.get("tg") is not None:
            row["tags"] = o["tg"]
        if "cat" in row and o.get("k") is not None:
            row["cat"] = o["k"]
        if o.get("sold_out"):
            row["soldOut"] = True
        elif "soldOut" in row:
            row["soldOut"] = False
        rows.append(row)
    return rows


def rebuild_seongji(offers_doc, stores_doc):
    """stores(seongji 스켈레톤) + offers(source=seongji) → index.html SEONGJI 객체"""
    store_rec = {s["id"]: s for s in stores_doc["stores"]}
    sj_offers = sorted((o for o in offers_doc["offers"] if o["source"] == "seongji"), key=lambda o: o["seq"])
    by_store = defaultdict(lambda: defaultdict(dict))   # store → ev_index → {item_index: offer}
    for o in sj_offers:
        ctx = o["context"]
        by_store[ctx["store_id"]][ctx["ev_index"]][ctx["item_index"]] = o

    stores = []
    for sid in stores_doc["store_order"]["seongji"]:
        rec = store_rec.get(sid)
        if rec is None or "seongji" not in rec:
            raise ValueError(f"SEONGJI store skeleton missing: {sid}")
        raw = copy.deepcopy(rec["seongji"])
        evs = raw.get("ev") or []
        for ei, ev in enumerate(evs):
            item_map = by_store.get(sid, {}).get(ei, {})
            items = []
            for ii in range(len(item_map)):
                o = item_map.get(ii)
                if o is None:
                    raise ValueError(f"SEONGJI item sequence gap: {sid} ev{ei} it{ii}")
                item = dict(o["ui"])
                if o.get("sale_price") is not None or "w" in item:
                    item["w"] = o.get("sale_price")
                if "fin" in item:
                    item["fin"] = o.get("conditional_price")
                if "d" in item:
                    item["d"] = o.get("product_id")
                if "v" in item and o.get("volume_ml") is not None:
                    item["v"] = o["volume_ml"]
                if "k" in item:
                    item["k"] = o.get("k")
                if "tg" in item:
                    item["tg"] = o.get("tg")
                if "soldout" in item:
                    item["soldout"] = 1 if o.get("sold_out") else 0
                if o.get("checked_at") is not None:
                    item["ck"] = o.get("checked_at")  # FEAT-001: 가격 신선도 3단계 라벨 기준일(checked_at)
                items.append(item)
            if item_map and len(item_map) != len(items):
                raise ValueError(f"SEONGJI item count mismatch: {sid} ev{ei}")
            ev["it"] = items
        stores.append(raw)

    meta = stores_doc["meta"]["seongji"]
    return {"asOf": meta.get("asOf"), "regions": meta.get("regions"), "areas": meta.get("areas"), "stores": stores}


def rebuild_detail_ids(products_doc):
    pby = {p["id"]: p for p in products_doc["products"]}
    out = {}
    for pid in products_doc["index_orders"]["detail_ids"]:
        p = pby.get(pid)
        if p is None or p.get("detail_id") is None:
            raise ValueError(f"DETAIL_IDS pid missing detail_id: {pid}")
        out[pid] = p["detail_id"]
    return out


def rebuild_detail_channel_count(products_doc):
    pby = {p["id"]: p for p in products_doc["products"]}
    out = {}
    for pid in products_doc["index_orders"]["detail_channel_count"]:
        p = pby.get(pid)
        if p is None or p.get("detail_channel_count") is None:
            raise ValueError(f"DETAIL_CHANNEL_COUNT pid missing: {pid}")
        out[pid] = p["detail_channel_count"]
    return out


def rebuild_region_by_pid(products_doc):
    pby = {p["id"]: p for p in products_doc["products"]}
    out = {}
    for pid in products_doc["index_orders"]["region_by_pid"]:
        p = pby.get(pid)
        if p is None or p.get("region_label") is None:
            raise ValueError(f"REGION_BY_PID pid missing: {pid}")
        out[pid] = p["region_label"]
    return out


def rebuild_wiwi(products_doc, offers_doc):
    """products.detail(+price_history) → detail_embed.html #wiwi-data JSON"""
    ph_by_product = defaultdict(list)
    for o in offers_doc["offers"]:
        if o["source"] == "price_history":
            ph_by_product[o["product_id"]].append(o)

    whiskies = []
    for p in products_doc["products"]:
        if p.get("detail") is None:
            continue
        detail = copy.deepcopy(p["detail"])
        rows = []
        ph_offers = sorted(ph_by_product.get(p["id"], []), key=lambda o: o["context"]["row_index"])
        for idx, o in enumerate(ph_offers):
            if o["context"]["row_index"] != idx:
                raise ValueError(f"price_history sequence gap: {p['id']} row {idx}")
            r = dict(o["ui"])
            if o.get("checked_at") is not None and "date" in r:
                r["date"] = o["checked_at"]
            if o.get("sale_price") is not None:
                r["price"] = o["sale_price"]
            if "source_url" in r:
                r["source_url"] = o.get("source_url")
            if "origPrice" in r:
                r["origPrice"] = o.get("list_price")
            if o.get("volume_ml") is not None and "vol" not in r:
                r["vol"] = o["volume_ml"]  # FEAT-002: 용량(vol_ml) 불일치 행 제외용
            rows.append(r)
        out = {}
        inserted = False
        for k, v in detail.items():
            out[k] = v
            if k == "coverage":
                out["price_history"] = rows
                inserted = True
        if not inserted:
            out["price_history"] = rows
        whiskies.append(out)

    return {
        "meta": products_doc["wiwi_meta"],
        "whiskies": whiskies,
        "channels": products_doc["wiwi_channels"],
        "deals": products_doc["wiwi_deals"],
    }


def rebuild_store_data(stores_doc):
    rec = {s["id"]: s for s in stores_doc["stores"]}
    stores = []
    for did in stores_doc["store_order"]["detail"]:
        r = rec.get(did)
        if r is None or "detail_store" not in r:
            raise ValueError(f"wiwi-store-data record missing: {did}")
        stores.append(copy.deepcopy(r["detail_store"]))
    return {"meta": stores_doc["meta"]["wiwi_store_data"], "stores": stores}


def rebuild_coords(stores_doc):
    return [{"n": c["n"], "k": c["k"], "lat": c["lat"], "lng": c["lng"], "ad": c["ad"]} for c in stores_doc["coords"]]


# ═══════════════════════════════════════════════════════════════════════════
# active_offer_rules 적용 (빌드 시 유효 최저가 계산)
# ═══════════════════════════════════════════════════════════════════════════
def active_offer_rules(offers, today, sby=None):
    """offers → (active 목록, 제외 카운트). 규칙:
    면세 제외 · 품절 제외 · 행사 종료 제외 · (product,store) 최신 checked_at 1건 · 최근 120일 우선.

    (product_id, store_id) 중복 정리 키:
      - store가 SEONGJI·상세 매장처럼 지점 단위 exact id(source=seongji/detail)면 (product, store) 그대로
      - 브랜드 단위로만 해석되는 store(brand__*)는 지점을 구분하지 못해 channel 문자열을 함께 키에 넣는다
        (그렇게 안 하면 '데일리샷'·'GS25' 같은 체인 행이 하나로 붕치며 최저가가 올라가는 부작용 — 78종 변동).
    """
    sby = sby or {}

    def dedupe_key(o):
        sid = o.get("store_id")
        if not sid or not o.get("product_id"):
            return None
        src = (sby.get(sid) or {}).get("source")
        if src in ("seongji", "detail"):
            return (o["product_id"], sid)
        return (o["product_id"], sid, (o.get("ui") or {}).get("channel"))

    excluded = Counter()
    passed = []
    for o in offers:
        if o.get("exclude_from_best"):
            excluded["best_excluded(flag)"] += 1
            continue
        if o.get("is_duty_free"):
            excluded["duty_free"] += 1
            continue
        if o.get("sold_out"):
            excluded["sold_out"] += 1
            continue
        if o.get("event_end") and str(o["event_end"]) < today:
            excluded["event_ended(event_end)"] += 1
            continue
        # WW-AZ-AUDIT-FIX-20261226 F-02: 과거 시세 kind/출처 · 월 단위 날짜 · 30일 초과 경과 행은 대표 확인 최저가에서 분리(detail JS effectiveBestRow와 동일)
        _ui = o.get("ui") or {}
        if W.is_past_kind_row(_ui) or not W.is_full_date_str(o.get("checked_at")) or W.days_since(o.get("checked_at"), today) > W.FRESH_WINDOW:
            excluded["stale_or_past(F-02)"] += 1
            continue
        if o["source"] == "price_history":
            ch = (o.get("ui") or {}).get("channel")
            if W.group_of(ch) == "ref":
                excluded["ref_channel"] += 1
                continue
            if W.is_event_ended_row(o["ui"], today):
                excluded["event_ended(note)"] += 1
                continue
            if W.is_sold_out_row(o["ui"]):
                excluded["sold_out(ui_kind)"] += 1
                continue
        passed.append(o)

    # 동일 (product_id, store_id) 최신 checked_at 1건 (store_id 미해석 행은 쌍을 만들 수 없어 그대로 유지)
    best = {}
    singles = []
    archived = 0
    for o in passed:
        if o["source"] != "price_history" or not o.get("product_id"):
            continue
        key = dedupe_key(o)
        if key is None:
            singles.append(o)
            continue
        cur = best.get(key)
        if cur is None:
            best[key] = o
        else:
            a = (str(o.get("checked_at") or ""), o["seq"])
            b = (str(cur.get("checked_at") or ""), cur["seq"])
            if a > b:
                best[key] = o
            archived += 1

    # product별 eligible(중복 정리 후) 행 → recent(120일) 우선 → 최저 sale_price → 최신 checked_at
    by_product = defaultdict(list)
    for o in list(best.values()) + singles:
        if o["product_id"] and o.get("sale_price") is not None:
            by_product[o["product_id"]].append(o)
    eff = {}
    recent_exists = {}
    for pid, rows in by_product.items():
        recent = [r for r in rows if W.days_since(r.get("checked_at"), today) <= W.TOP_WINDOW]
        recent_exists[pid] = bool(recent)
        pool = recent if recent else rows
        mp = min(r["sale_price"] for r in pool)
        cands = [r for r in pool if r["sale_price"] == mp]
        eff[pid] = sorted(cands, key=lambda r: str(r.get("checked_at") or ""), reverse=True)[0]
    return {"excluded": dict(excluded), "archived_duplicates": archived, "effective_best": eff,
            "recent_exists": recent_exists}


# ═══════════════════════════════════════════════════════════════════════════
# QA 게이트
# ═══════════════════════════════════════════════════════════════════════════
def qa_data(products_doc, stores_doc, offers_doc, news_doc, today):
    errors, warnings, info = [], [], {}

    products = products_doc["products"]
    stores = stores_doc["stores"]
    offers = offers_doc["offers"]

    # 1) 중복 ID
    for label, ids in [("product", [p["id"] for p in products]), ("store", [s["id"] for s in stores]),
                       ("offer", [o["offer_id"] for o in offers]), ("news", [n.get("id") for n in news_doc["news"]])]:
        dup = [k for k, v in Counter(ids).items() if v > 1]
        info[f"duplicate_{label}_id"] = len(dup)
        if dup:
            errors.append({"check": f"duplicate_{label}_id", "count": len(dup), "sample": dup[:10]})

    pby = {p["id"]: p for p in products}
    sby = {s["id"]: s for s in stores}

    # 2) vol_ml 누락
    vol_missing_products = [p["id"] for p in products if not p.get("vol_ml")]
    items_offers = [o for o in offers if o["source"] == "items"]
    vol_missing_items = [o["offer_id"] for o in items_offers if not o.get("volume_ml")]
    info["vol_missing_products"] = len(vol_missing_products)
    info["vol_missing_items"] = len(vol_missing_items)
    info["vol_missing_items_detail"] = [{"offer_id": o["offer_id"], "product_id": o["product_id"],
                                          "name": o["ui"].get("name")} for o in items_offers if not o.get("volume_ml")]
    warnings.append({"check": "vol_missing", "count": len(vol_missing_items), "product_master": len(vol_missing_products),
                     "note": "ITEMS vol 누락 2건(조니워커 블루 각인 이벤트·제임슨 미니 블랙 키트)과 상품 마스터 21건은 기준선과 동일(추정 금지)."})

    # 3) FK
    bad_prod = [o["offer_id"] for o in offers if o.get("product_id") is not None and o["product_id"] not in pby]
    bad_store = [o["offer_id"] for o in offers if o.get("store_id") is not None and o["store_id"] not in sby]
    bad_detail = [p["id"] for p in products if p.get("detail_id") and p["detail_id"] not in pby]
    seongji_dangling = [o["offer_id"] for o in offers if o["source"] == "seongji"
                        and o["ui"].get("d") and o["ui"]["d"] not in pby]
    info["fk"] = {"offer_product_broken": len(bad_prod), "offer_store_broken": len(bad_store),
                  "product_detail_id_broken": len(bad_detail), "seongji_d_dangling": len(seongji_dangling),
                  "store_unresolved_offers": sum(1 for o in offers if not o.get("store_id"))}
    for k, v in [("offer_product_fk", bad_prod), ("offer_store_fk", bad_store), ("product_detail_id_fk", bad_detail),
                 ("seongji_d_fk", seongji_dangling)]:
        if v:
            errors.append({"check": k, "count": len(v), "sample": v[:10]})

    # 4) 가격 <= 0
    bad_price = [o["offer_id"] for o in offers if o.get("sale_price") is not None
                 and (not isinstance(o["sale_price"], (int, float)) or o["sale_price"] <= 0)]
    info["price_le_zero"] = len(bad_price)
    if bad_price:
        errors.append({"check": "price_le_zero", "count": len(bad_price), "sample": bad_price[:10]})
    info["price_null"] = sum(1 for o in offers if o.get("sale_price") is None)

    # 5) 면세(DATA-DF-001)
    duty_free = [o for o in offers if o.get("is_duty_free")]
    info["duty_free_flagged"] = len(duty_free)
    if duty_free:
        warnings.append({"check": "duty_free_rows_excluded_at_build", "count": len(duty_free),
                         "note": "빌드 시 active 집계에서 자동 제외됨"})

    # 6) 용량 오매핑
    vol_conflicts = []
    for o in offers:
        if o["source"] != "seongji" or not o.get("product_id"):
            continue
        p = pby.get(o["product_id"])
        if not p:
            continue
        v = o.get("volume_ml")
        pv = p.get("vol_ml")
        if v is not None and pv is not None and int(v) != int(pv):
            vol_conflicts.append({"offer_id": o["offer_id"], "product_id": p["id"], "product_vol": pv,
                                  "item_vol": v, "item_name": o["ui"].get("p"), "store_id": o["store_id"]})
    small = [x for x in vol_conflicts if x["item_vol"] < x["product_vol"]]
    info["volume_mismap"] = {"total": len(vol_conflicts), "small_to_large": len(small),
                             "small_to_large_500_to_700": sum(1 for x in small if x["item_vol"] == 500 and x["product_vol"] == 700)}
    if vol_conflicts:
        warnings.append({"check": "volume_mismap_remaining", "count": len(vol_conflicts),
                         "small_to_large": len(small),
                         "note": "기준선 잔여 오매핑(500ml→700ml 6건 포함). audit_report.json volume_mismap의 권장 교정안 참조."})

    # 7) 편의점 k/tg
    cvs_viol = []
    for o in offers:
        if o["source"] != "seongji":
            continue
        s = sby.get(o.get("store_id")) or {}
        if s.get("channel_group") == "cvs" and (not o.get("k") or not o.get("tg")):
            cvs_viol.append(o["offer_id"])
    info["cvs_missing_k_tg"] = len(cvs_viol)
    if cvs_viol:
        warnings.append({"check": "cvs_requires_k_tg", "count": len(cvs_viol),
                         "note": "레거시 편의점 행 tg(null) 누락. 신규 행 기준 필수."})

    # 8) 청주페이 bf 배지 토큰 금지 (청주페이 가맹 매장 한정)
    chongju_viol = []
    for o in offers:
        if o["source"] != "seongji":
            continue
        s = sby.get(o.get("store_id")) or {}
        pay_txt = json.dumps((s.get("seongji") or {}).get("pay", ""), ensure_ascii=False)
        if "청주페이" not in pay_txt:
            continue
        for b in (o["ui"].get("bf") or []):
            if W.CHEONGJU_PAY_FORBIDDEN_RE.search(f"{b.get('t', '')} {b.get('c', '')}"):
                chongju_viol.append({"offer_id": o["offer_id"], "bf": b})
    info["cheongju_badge_violations"] = len(chongju_viol)
    if chongju_viol:
        errors.append({"check": "cheongju_pay_badge_forbidden", "count": len(chongju_viol), "sample": chongju_viol[:5]})

    # 9) active_offer_rules 적용 결과
    act = active_offer_rules(offers, today, sby)
    eff = act["effective_best"]
    # 규칙 위반 검증: effective_best 행이 면세·품절·행사종료·오래된 행(최근 있음) 아님
    eff_viol = []
    for pid, o in eff.items():
        if o.get("is_duty_free") or o.get("sold_out"):
            eff_viol.append((pid, "duty/soldout"))
        if o.get("event_end") and str(o["event_end"]) < today:
            eff_viol.append((pid, "event_end"))
        if W.is_event_ended_row(o["ui"], today):
            eff_viol.append((pid, "note_ended"))
        if o["source"] == "price_history" and W.group_of(o["ui"].get("channel")) == "ref":
            eff_viol.append((pid, "ref_channel"))
        # 120일 가드: recent_exists(적격 행 중 120일 내 존재)인데 effective_best가 120일 밖이면 위반
        if act["recent_exists"].get(pid) and W.days_since(o.get("checked_at"), today) > W.TOP_WINDOW:
            eff_viol.append((pid, "120d_guard"))
    info["active_rules"] = {
        "excluded": act["excluded"],
        "archived_duplicates": act["archived_duplicates"],
        "products_with_effective_best": len(eff),
        "effective_best_violations": len(eff_viol),
    }
    if eff_viol:
        errors.append({"check": "active_offer_rules", "count": len(eff_viol), "sample": eff_viol[:10]})

    return {"errors": errors, "warnings": warnings, "info": info, "active": act}


def predeploy_gate(root):
    """qa/ww_predeploy_gate.py 와 동일 기준 재현 (outputs 검증용)"""
    idx = open(os.path.join(root, "index.html"), encoding="utf-8").read()
    idxd = W.load_index_data(idx)
    ITEMS, BOTTLES = idxd["ITEMS"], idxd["BOTTLES"]
    pids = sorted({it.get("pid") or it.get("id") for it in ITEMS if it.get("pid") or it.get("id")})
    noimg = [p for p in pids if not (BOTTLES.get(p) or "").strip()]
    novol = [(it.get("pid"), it.get("name")) for it in ITEMS if not it.get("vol")]
    res = {
        "image_missing": len(noimg), "image_missing_pids": noimg,
        "vol_missing": len(novol), "vol_missing_items": novol,
        "total_items": len(ITEMS), "total_bottles": len(BOTTLES), "total_pids": len(pids),
    }
    news_index = os.path.join(root, "news", "index.html")
    if os.path.exists(news_index):
        NEWS = idxd["NEWS"]
        inline = [n for n in NEWS if not n.get("pinned")]
        inline_ids = [n.get("id") for n in sorted(inline, key=lambda n: (n.get("date") or ""), reverse=True)]
        live_html = open(news_index, encoding="utf-8").read()
        cards = re.findall(r'<a class="ncard" href="/news/([^"/]+)\.html">', live_html)
        pinned_ids = {n.get("id") for n in NEWS if n.get("pinned")}
        cards_static = [c for c in cards if c not in pinned_ids]
        res["news_sync_ok"] = inline_ids == cards_static
    http_links = re.findall(r'(?:href|src)="(http://[^"]+)"', idx)
    res["http_links"] = len(http_links)
    return res


def js_syntax_check(html, label):
    """인라인 <script>(src 없음, JSON/LD 제외) 구문 검사 — node 있으면 node --check, 없으면 esprima."""
    node = shutil.which("node")
    blocks = re.findall(r"<script([^>]*)>(.*?)</script>", html, re.S)
    results = []
    for i, (attrs, body) in enumerate(blocks):
        if re.search(r"\bsrc\s*=", attrs):
            continue
        if "application/json" in attrs or "application/ld+json" in attrs:
            # JSON 블록은 JSON.parse 로 검증
            try:
                json.loads(body)
                results.append({"block": i, "kind": "json", "ok": True})
            except Exception as e:  # noqa: BLE001
                results.append({"block": i, "kind": "json", "ok": False, "error": str(e)[:200]})
            continue
        # detail_embed 템플릿 플레이스홀더(%%WIWI_*%%)는 검사용으로 안전한 리터럴 치환
        # (문자열/정규식 안의 %%...%%는 원래 JS 문자열이라 그대로 둔다)
        code = re.sub(r"=\s*%%WIWI_WISHED%%", "= false", body)
        code = re.sub(r"=\s*%%WIWI_SHARE_HASH%%", '= ""', code)
        if node:
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as tf:
                tf.write(code)
                tmp = tf.name
            try:
                r = subprocess.run([node, "--check", tmp], capture_output=True, text=True)
                ok = r.returncode == 0
                results.append({"block": i, "kind": "js", "ok": ok, "error": (r.stderr or "")[:300] if not ok else ""})
            finally:
                os.unlink(tmp)
        else:
            try:
                import esprima  # type: ignore
                esprima.parseScript(code)
                results.append({"block": i, "kind": "js", "ok": True})
            except Exception as e:  # noqa: BLE001
                results.append({"block": i, "kind": "js", "ok": False, "error": str(e)[:300]})
    return {"label": label, "node_available": bool(node), "method": "node --check" if node else "esprima.parseScript (node 미설치 fallback)",
            "blocks_checked": len(results), "failures": [r for r in results if not r["ok"]], "all_ok": all(r["ok"] for r in results)}


def compare_blocks(base_idx_html, out_idx_html, base_det_html, out_det_html):
    bidx = W.load_index_data(base_idx_html)
    oidx = W.load_index_data(out_idx_html)
    bdet = W.load_detail_data(base_det_html)
    odet = W.load_detail_data(out_det_html)
    res = {}
    for k in ["BOTTLES", "ITEMS", "DETAIL_IDS", "DETAIL_CHANNEL_COUNT", "REGION_BY_PID", "SEONGJI", "NEWS"]:
        res["index." + k] = (bidx[k] == oidx[k])
    res["detail.wiwi-data"] = (bdet["wiwi"] == odet["wiwi"])
    res["detail.wiwi-store-data"] = (bdet["store_data"] == odet["store_data"])
    res["detail.wiwi-coords-data"] = (bdet["coords"] == odet["coords"])
    res["detail.wiwi-bottom-picks"] = (bdet["bottom_picks"] == odet["bottom_picks"])
    return res, bidx, oidx, bdet, odet


def compare_effective_best(act, wiwi_doc, offers_doc, today):
    """빌더 active_offer_rules 결과 ↔ 사이트 JS(effectiveBestRow 이식) 결과 대조.
    차이는 대부분 상품 detail에 남은 w.deals(확인 14행)에서 나옴 — Phase 2에서 offers 편입 대상."""
    eff = act["effective_best"]
    diff = []
    for w in wiwi_doc["whiskies"]:
        js = W.effective_best_row(w, today)
        e = eff.get(w["id"])
        jp, ep = (js or {}).get("price"), (e or {}).get("sale_price")
        if jp != ep:
            diff.append({"product_id": w["id"], "js_effective_best": jp, "js_channel": (js or {}).get("channel"),
                         "builder_effective_best": ep,
                         "builder_channel": ((e or {}).get("ui") or {}).get("channel")})
    deal_rows = sum(len(v) for w in wiwi_doc["whiskies"] for v in (w.get("deals") or {}).values() if v)
    deal_confirmed = sum(1 for w in wiwi_doc["whiskies"] for v in (w.get("deals") or {}).values()
                         for r in (v or []) if r.get("status") == "확인")
    return {"whiskies_compared": len(wiwi_doc["whiskies"]), "same_price": len(wiwi_doc["whiskies"]) - len(diff),
            "diff_count": len(diff), "diff_sample": diff[:20],
            "detail_deals_rows": deal_rows, "detail_deals_confirmed_rows": deal_confirmed,
            "note": "builder effective_best는 offers(price_history)만 사용. 사이트 JS는 w.deals(확인 행)도 rowsFor에 포함하므로 차이의 상당수가 deals 잔여분에서 발생."}


def key_product_compare(bidx, oidx, bdet, odet, products_doc):
    """주요 상품 1:1 대조"""
    keys = [
        ("balvenie-12-doublewood", "발베니 12년 더블우드"),
        ("balvenie-12-single-barrel", "발베니 12년 싱글배럴"),
        ("x-9d964644", "달모어 12년"),
        ("makers-mark-sweater", "메이커스 마크 스웨터"),
        ("x-130991c7", "1792 싱글배럴"),
    ]
    bw = {w["id"]: w for w in bdet["wiwi"]["whiskies"]}
    ow = {w["id"]: w for w in odet["wiwi"]["whiskies"]}
    out = []
    for pid, label in keys:
        bitems = [it for it in bidx["ITEMS"] if it.get("pid") == pid]
        oitems = [it for it in oidx["ITEMS"] if it.get("pid") == pid]
        bwit, owit = bw.get(pid), ow.get(pid)
        # 상세 id 매핑이 다른 pid도 있으므로
        did = bidx["DETAIL_IDS"].get(pid)
        if bwit is None and did:
            bwit, owit = bw.get(did), ow.get(did)
        bitems_sorted = sorted(bitems, key=lambda x: x.get("id", 0))
        oitems_sorted = sorted(oitems, key=lambda x: x.get("id", 0))
        out.append({
            "pid": pid, "label": label,
            "items_count": (len(bitems), len(oitems)),
            "items_equal": bitems_sorted == oitems_sorted,
            "whisky_equal": (bwit == owit),
            "current_best": {
                "baseline": (bwit or {}).get("current_best", {}).get("price"),
                "built": (owit or {}).get("current_best", {}).get("price"),
                "equal": ((bwit or {}).get("current_best") == (owit or {}).get("current_best")),
            },
            "price_history_rows": (len((bwit or {}).get("price_history") or []), len((owit or {}).get("price_history") or [])),
            "observed_low": {
                "baseline": (bwit or {}).get("observed_low", {}).get("price"),
                "built": (owit or {}).get("observed_low", {}).get("price"),
            },
            "ok": (bitems_sorted == oitems_sorted) and (bwit == owit),
        })

    # 매장 단위 대조: 가나주류 33종, CU 청주복대뚜뚜점 24행
    bs = {s["i"]: s for s in bidx["SEONGJI"]["stores"]}
    os_ = {s["i"]: s for s in oidx["SEONGJI"]["stores"]}
    for sid, label in [("seoul_gana_dongdaemun", "가나주류백화점 동대문할인점 (33종)"),
                       ("chungcheong_cu_cheongju_bokdae", "CU 청주복대뚜뚜점 (24행)")]:
        bstore, ostore = bs.get(sid), os_.get(sid)
        bcount = sum(len(ev.get("it", [])) for ev in (bstore or {}).get("ev", []))
        ocount = sum(len(ev.get("it", [])) for ev in (ostore or {}).get("ev", []))
        out.append({
            "pid": sid, "label": label, "store_rows": (bcount, ocount),
            "store_equal": bstore == ostore, "ok": bstore == ostore and bcount == ocount,
            "events": [ev.get("t") for ev in (ostore or {}).get("ev", [])],
        })
    return out


# ═══════════════════════════════════════════════════════════════════════════
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="/workspace/ww_ssot/data")
    ap.add_argument("--template-dir", default="/workspace/ww_ssot/baseline")
    ap.add_argument("--out-dir", default="/workspace/ww_ssot/build_test")
    ap.add_argument("--baseline-dir", default="/workspace/ww_ssot/baseline")
    ap.add_argument("--report", default=None)
    ap.add_argument("--today", default=None, help="빌드 당일 YYYY-MM-DD (기본: wiwi_meta.as_of)")
    args = ap.parse_args()

    data_dir = args.data_dir
    products_doc = json.load(open(os.path.join(data_dir, "products.json"), encoding="utf-8"))
    stores_doc = json.load(open(os.path.join(data_dir, "stores.json"), encoding="utf-8"))
    offers_doc = json.load(open(os.path.join(data_dir, "offers.json"), encoding="utf-8"))
    news_doc = json.load(open(os.path.join(data_dir, "news.json"), encoding="utf-8"))

    today = args.today or products_doc.get("as_of") or W.AS_OF

    # ── 1) 데이터 QA ──
    qa = qa_data(products_doc, stores_doc, offers_doc, news_doc, today)

    # ── 2) 블록 재생성 ──
    bottles = rebuild_bottles(products_doc)
    items = rebuild_items(offers_doc, products_doc)
    seongji = rebuild_seongji(offers_doc, stores_doc)
    detail_ids = rebuild_detail_ids(products_doc)
    dcc = rebuild_detail_channel_count(products_doc)
    region = rebuild_region_by_pid(products_doc)
    news_list = news_doc["news"]
    wiwi = rebuild_wiwi(products_doc, offers_doc)
    store_data = rebuild_store_data(stores_doc)
    coords = rebuild_coords(stores_doc)

    # ── 3) 템플릿에 주입 ──
    idx_html = open(os.path.join(args.template_dir, "index.html"), encoding="utf-8").read()
    det_html = open(os.path.join(args.template_dir, "detail_embed.html"), encoding="utf-8").read()

    idx_html, _ = W.replace_two_consts_on_line(
        idx_html, "BOTTLES", W.dump_compact(bottles), "ITEMS", W.dump_compact(items))
    idx_html, _ = W.replace_const_block(idx_html, "DETAIL_IDS", W.dump_compact(detail_ids))
    idx_html, _ = W.replace_const_block(idx_html, "DETAIL_CHANNEL_COUNT", W.dump_compact(dcc))
    idx_html, _ = W.replace_const_block(idx_html, "REGION_BY_PID", W.dump_compact(region))
    idx_html, _ = W.replace_const_block(idx_html, "SEONGJI", W.dump_compact(seongji))
    idx_html, _ = W.replace_const_block(idx_html, "NEWS", W.dump_spaced(news_list))

    det_html, _ = W.replace_json_script(det_html, "wiwi-data", W.dump_compact(wiwi))
    det_html, _ = W.replace_json_script(det_html, "wiwi-store-data", W.dump_compact(store_data))
    det_html, _ = W.replace_json_script(det_html, "wiwi-coords-data", W.dump_compact(coords))

    # ── 4) 출력 ──
    os.makedirs(os.path.join(args.out_dir, "data"), exist_ok=True)
    os.makedirs(os.path.join(args.out_dir, "news"), exist_ok=True)
    out_idx = os.path.join(args.out_dir, "index.html")
    out_det = os.path.join(args.out_dir, "data", "detail_embed.html")
    with open(out_idx, "w", encoding="utf-8") as f:
        f.write(idx_html)
    with open(out_det, "w", encoding="utf-8") as f:
        f.write(det_html)
    # gate 재현용 news/index.html 복사(템플릿에 있으면)
    tpl_news = os.path.join(args.template_dir, "news", "index.html")
    if os.path.exists(tpl_news):
        shutil.copyfile(tpl_news, os.path.join(args.out_dir, "news", "index.html"))

    # ── 5) 생성물 검증 ──
    out_errors = list(qa["errors"])
    out_warnings = list(qa["warnings"])

    # '싼' 0건
    s_ssin = {"index.html": idx_html.count("싼"), "detail_embed.html": det_html.count("싼")}
    if any(s_ssin.values()):
        out_errors.append({"check": "forbidden_word_ssin", "count": sum(s_ssin.values()), "detail": s_ssin})

    # script 짝 / placeholders
    script_pairs = {
        "index.html": (idx_html.count("<script"), idx_html.count("</script>")),
        "detail_embed.html": (det_html.count("<script"), det_html.count("</script>")),
    }
    if script_pairs["index.html"][0] != script_pairs["index.html"][1] or script_pairs["detail_embed.html"][0] != script_pairs["detail_embed.html"][1]:
        out_errors.append({"check": "script_tag_pair", "detail": script_pairs})

    # 구문 검사
    syn_idx = js_syntax_check(idx_html, "index.html")
    syn_det = js_syntax_check(det_html, "detail_embed.html")
    for s in (syn_idx, syn_det):
        if not s["all_ok"]:
            out_errors.append({"check": f"js_syntax_{s['label']}", "failures": s["failures"][:5]})

    # predeploy gate 재현
    gate = predeploy_gate(args.out_dir)

    # ── 6) 기준선 1:1 대조 ──
    base_idx_path = os.path.join(args.baseline_dir, "index.html")
    base_det_path = os.path.join(args.baseline_dir, "detail_embed.html")
    base_idx_html = open(base_idx_path, encoding="utf-8").read()
    base_det_html = open(base_det_path, encoding="utf-8").read()
    block_eq, bidx, oidx, bdet, odet = compare_blocks(base_idx_html, idx_html, base_det_html, det_html)
    key_cmp = key_product_compare(bidx, oidx, bdet, odet, products_doc)
    eff_cmp = compare_effective_best(qa["active"], odet["wiwi"], offers_doc, today)

    ok = len(out_errors) == 0
    report = {
        "schema": SCHEMA,
        "generated_at_iso": __import__("datetime").datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "today": today,
        "inputs": {
            "data_dir": data_dir,
            "template_dir": args.template_dir,
            "baseline_dir": args.baseline_dir,
            "out_dir": args.out_dir,
            "counts": {
                "products": len(products_doc["products"]),
                "stores": len(stores_doc["stores"]),
                "offers": len(offers_doc["offers"]),
                "news": len(news_list),
                "items_rows": len(items),
                "seongji_stores": len(seongji["stores"]),
                "wiwi_whiskies": len(wiwi["whiskies"]),
                "store_data_stores": len(store_data["stores"]),
                "coords": len(coords),
            },
        },
        "outputs": {
            "index.html": {"path": out_idx, "bytes": os.path.getsize(out_idx), "sha256": sha256_file(out_idx)},
            "detail_embed.html": {"path": out_det, "bytes": os.path.getsize(out_det), "sha256": sha256_file(out_det)},
        },
        "qa_data": {"errors": qa["errors"], "warnings": qa["warnings"], "info": qa["info"]},
        "qa_output": {
            "errors": out_errors, "forbidden_ssin": s_ssin, "script_pairs": script_pairs,
            "js_syntax": {"index": syn_idx, "detail": syn_det},
            "predeploy_gate": gate,
        },
        "baseline_compare": {"blocks_equal": block_eq, "all_blocks_equal": all(block_eq.values())},
        "active_rules_vs_runtime": eff_cmp,
        "key_products_compare": key_cmp,
        "all_key_products_ok": all(k["ok"] for k in key_cmp),
        "RESULT": "PASS" if ok else "FAIL",
    }

    rp = args.report or os.path.join(args.out_dir, "build_report.json")
    with open(rp, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    print(json.dumps({
        "RESULT": report["RESULT"],
        "outputs": {k: v["bytes"] for k, v in report["outputs"].items()},
        "qa_errors": [e.get("check") for e in out_errors],
        "qa_warnings": [w.get("check") for w in out_warnings],
        "all_blocks_equal": report["baseline_compare"]["all_blocks_equal"],
        "blocks_equal": block_eq,
        "all_key_products_ok": report["all_key_products_ok"],
        "js_syntax_ok": {"index": syn_idx["all_ok"], "detail": syn_det["all_ok"], "method": syn_idx["method"]},
        "predeploy_gate": gate,
    }, ensure_ascii=False, indent=1))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
