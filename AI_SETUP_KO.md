# Chemical Balancer 11.1 · Cloudflare 연결

기존 10.1 또는 11.0 저장소용 업데이트입니다. ZIP을 풀고 파일과 static 폴더를 저장소 루트에 올려 같은 경로만 교체하세요. 기존 엔진은 남겨 두세요. 새 Worker나 도메인이 필요 없습니다.

1. https://dash.cloudflare.com 에 로그인하고 계정에서 Workers AI를 검색합니다.
2. Use REST API → Create a Workers AI API Token → 대상 계정과 Workers AI 권한 확인 → Create API Token → Copy API Token. Account ID도 복사합니다.
3. Render에서 chemical-balancer 서비스 → Environment → Edit에 아래 두 값을 저장하고 재배포합니다. GitHub, 채팅 또는 스크린샷에 토큰을 노출하지 마세요.
   - CLOUDFLARE_ACCOUNT_ID 는 32자리 계정 ID
   - CLOUDFLARE_API_TOKEN 은 토큰 원문만 입력
4. DISABLE_OLLAMA=1 유지. OPENAI_API_KEY는 사용하지 않습니다. Workers Free 플랜을 유지하세요.
5. /api/tutor 에서 cloudflare 표시를 확인하세요. 이는 설정 인식만 의미합니다. AI 탭에서 “물의 분해 반응식을 설명해 줘”를 입력해 답변과 검산 결과를 확인해야 인증까지 검증됩니다.

질문 및 이전 검산식과 선택한 사진은 Cloudflare로 전송됩니다. 개인정보는 제외하세요. 사진은 10 MB 이하로 식만 잘라 넣고 첨자와 전하를 대조하세요. AI의 생성물과 설명은 추정입니다. 검산은 원소와 전하만 확인합니다.

무료 한도는 계정 전체에 적용됩니다. 앱은 프로세스별로 분당 8회, 동시 2회, 24시간 50회까지 호출합니다. TUTOR_DAILY_LIMIT로 일일 횟수를 조정합니다. 재시작 시 앱 카운터가 초기화됩니다. 텍스트 결과는 메모리에 10분간 캐시하며 사진 요청은 캐시하지 않습니다. 한도 초과 시 일반 계산기를 이용하세요. 유료 플랜에서는 비용이 발생할 수 있습니다.

Mac 로컬 텍스트 모드는 Ollama를 켜고 프로젝트 폴더에서 다음을 실행하세요.

    DISABLE_OLLAMA=0 TUTOR_LOCAL=1 python3 -m uvicorn app:app --host 127.0.0.1 --port 8000

공식 안내 https://developers.cloudflare.com/workers-ai/get-started/rest-api/
