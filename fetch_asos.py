"""기상청 ASOS 일자료(공공데이터포털) 자동 수집.

- 지점: 환경변수 STN_IDS (기본 152 = 울산), 쉼표로 여러 개 가능
- 매 실행마다 최근 LOOKBACK_DAYS일(기본 10일)을 다시 받아 빈 날을 채움
- 파일이 없으면 BACKFILL_START(기본 2026-11-01)부터 한 번에 받아 옴
- 저장: data/{지점}/{연도}.csv  (tm 기준 중복 없이 정렬)
"""
import csv, json, os, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

API = "https://apis.data.go.kr/1360000/AsosDalyInfoService/getWthrDataList"
KEY = os.environ.get("KMA_API_KEY", "").strip()
STNS = [s.strip() for s in os.environ.get("STN_IDS", "152").split(",") if s.strip()]
LOOKBACK = int(os.environ.get("LOOKBACK_DAYS", "10"))
BACKFILL = os.environ.get("BACKFILL_START", "2026-11-01")
KST = timezone(timedelta(hours=9))


def fetch(stn, start, end):
    rows, page = [], 1
    while True:
        q = urllib.parse.urlencode({
            "serviceKey": KEY, "pageNo": page, "numOfRows": 999, "dataType": "JSON",
            "dataCd": "ASOS", "dateCd": "DAY", "startDt": start.strftime("%Y%m%d"),
            "endDt": end.strftime("%Y%m%d"), "stnIds": stn})
        for attempt in range(4):
            try:
                with urllib.request.urlopen(f"{API}?{q}", timeout=60) as r:
                    body = r.read().decode("utf-8")
                data = json.loads(body)
                break
            except Exception as e:  # 일시 오류는 재시도
                if attempt == 3:
                    sys.exit(f"[{stn}] 요청 실패: {e}\n{body[:300] if 'body' in locals() else ''}")
                time.sleep(5 * (attempt + 1))
        head = data["response"]["header"]
        if head["resultCode"] == "03":  # NO_DATA
            return rows
        if head["resultCode"] != "00":
            sys.exit(f"[{stn}] API 오류 {head['resultCode']}: {head['resultMsg']}")
        body_ = data["response"]["body"]
        items = body_["items"]["item"]
        rows += items if isinstance(items, list) else [items]
        if page * 999 >= int(body_["totalCount"]):
            return rows
        page += 1


def load(path):
    if not os.path.exists(path):
        return {}, []
    with open(path, newline="", encoding="utf-8") as f:
        rd = csv.DictReader(f)
        return {r["tm"]: r for r in rd}, rd.fieldnames or []


def main():
    if not KEY:
        sys.exit("KMA_API_KEY 가 비어 있습니다 (저장소 Secret 확인).")
    end = datetime.now(KST).date() - timedelta(days=1)  # API는 전날까지 제공
    for stn in STNS:
        has_any = os.path.isdir(f"data/{stn}") and os.listdir(f"data/{stn}")
        start = (datetime.strptime(BACKFILL, "%Y-%m-%d").date() if not has_any
                 else end - timedelta(days=LOOKBACK - 1))
        rows = fetch(stn, start, end)
        print(f"[{stn}] {start} ~ {end}: {len(rows)}일 수신")
        by_year = {}
        for r in rows:
            by_year.setdefault(r["tm"][:4], []).append(r)
        for year, new in by_year.items():
            path = f"data/{stn}/{year}.csv"
            os.makedirs(os.path.dirname(path), exist_ok=True)
            old, cols = load(path)
            for r in new:
                old[r["tm"]] = {k: ("" if v is None else v) for k, v in r.items()}
            cols = list(dict.fromkeys(cols + [k for r in new for k in r]))
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
                w.writeheader()
                for tm in sorted(old):
                    w.writerow(old[tm])
            print(f"  -> {path}: {len(old)}일 (마지막 {max(old)})")


if __name__ == "__main__":
    main()
