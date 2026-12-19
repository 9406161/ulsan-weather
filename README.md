# ulsan-weather

울산 ASOS(152) 일자료 자동 수집 (기상청 공공데이터포털 API)

- 매일 09:10, 15:10(한국시간) 자동 실행 — 최근 10일을 다시 받아 빠진 날을 채움
- 저장 위치: `data/152/{연도}.csv` (기상청 API 항목명 그대로: tm=날짜, avgTa=평균기온, sumRn=일강수량 …)
- 인증키: 저장소 Settings → Secrets → Actions 의 `KMA_API_KEY`
- 수동 실행: Actions → "울산 ASOS 일자료 수집" → Run workflow
