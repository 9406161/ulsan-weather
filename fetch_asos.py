"""기상청 ASOS 일자료(공공데이터포털) 자동 수집.

- 지점: 환경변수 STN_IDS (기본 152 = 울산), 쉼표로 여러 개 가능
- 매 실행마다 최근 LOOKBACK_DAYS일(기본 10일)을 다시 받아 빈 날을 채움
  (그보다 오래 밀렸으면 마지막으로 받은 날부터)
- 기상청 서버가 가끔 몇 분씩 연결을 받지 않는다. 짧게 여러 번 다시 걸어 보고, 그래도 안 되면
  경고만 남기고 끝낸다(다음 실행이 빈 날을 채운다). 마지막 자료가 ALERT_DAYS일(기본 3일) 이상
  밀렸을 때만 실패로 끝내서 GitHub가 메일을 보내게 한다.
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
ALERT = int(os.environ.get("ALERT_DAYS", "3"))
TRIES, WAIT, PAUSE = 8, 30, 20   # 30초씩 8번, 사이에 20초 쉼 (다 실패해도 7분 안에 끝남)
KST = timezone(timedelta(hours=9))


class Unreachable(Exception):
    """여러 번 걸어도 받지 못함"""


def hide(text):
    """실행 기록은 누구나 볼 수 있으므로 인증키가 섞여 나가지 않게 가린다"""
    for k in {KEY, urllib.parse.quote(KEY, safe=""), urllib.parse.quote_plus(KEY)} - {""}:
        text = text.replace(k, "***")
    return text


def fetch(stn, start, end):
    rows, page = [], 1
    while True:
        q = urllib.parse.urlencode({
            "serviceKey": KEY, "pageNo": page, "numOfRows": 999, "dataType": "JSON",
            "dataCd": "ASOS", "dateCd": "DAY", "startDt": start.strftime("%Y%m%d"),
            "endDt": end.strftime("%Y%m%d"), "stnIds": stn})
        for attempt in range(1, TRIES + 1):
            body = ""
            try:
                with urllib.request.urlopen(f"{API}?{q}", timeout=WAIT) as r:
                    body = r.read().decode("utf-8", "replace")
                data = json.loads(body)
                head = data["response"]["header"]
                if head["resultCode"] not in ("00", "03"):
                    raise ValueError(f"API 오류 {head['resultCode']}: {head['resultMsg']}")
                break
            except Exception as e:
                why = hide(" ".join(f"{e} {body[:200]}".split()))
                print(f"[{stn}] {attempt}/{TRIES}번째 실패: {why}", flush=True)
                if attempt == TRIES:
                    raise Unreachable(why)
                time.sleep(PAUSE)
        if head["resultCode"] == "03":  # NO_DATA
            return rows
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


def last_day(stn):
    """저장된 마지막 날짜 (없으면 None)"""
    d = f"data/{stn}"
    for name in sorted(os.listdir(d), reverse=True) if os.path.isdir(d) else []:
        if name.endswith(".csv"):
            rows, _ = load(f"{d}/{name}")
            if rows:
                return datetime.strptime(max(rows), "%Y-%m-%d").date()
    return None


def save(stn, rows):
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


def main():
    if not KEY:
        sys.exit("KMA_API_KEY 가 비어 있습니다 (저장소 Secret 확인).")
    end = datetime.now(KST).date() - timedelta(days=1)  # API는 전날까지 제공
    late = []
    for stn in STNS:
        last = last_day(stn)
        start = (datetime.strptime(BACKFILL, "%Y-%m-%d").date() if last is None
                 else min(last, end - timedelta(days=LOOKBACK - 1)))
        why = ""
        try:
            rows = fetch(stn, start, end)
            print(f"[{stn}] {start} ~ {end}: {len(rows)}일 수신")
            save(stn, rows)
        except Unreachable as e:
            why = str(e)
        last = last_day(stn)
        behind = (end - last).days if last else None
        if why and behind is not None and behind < ALERT:
            print(f"::warning title=이번에는 못 받음::기상청 서버 응답 없음 ({why}). "
                  f"마지막 자료 {last}. 다음 실행에서 이어서 받습니다.")
        elif behind is None or behind >= ALERT:
            late.append(f"[{stn}] 마지막 자료 {last}, {behind}일 밀림. {why}".strip())
    if late:
        sys.exit("자료가 오래 밀렸습니다. 인증키 만료나 기상청 장애를 확인하세요.\n" + "\n".join(late))


if __name__ == "__main__":
    main()
