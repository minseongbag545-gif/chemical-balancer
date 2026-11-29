# 무료 공개 배포 안내

1. GitHub에서 chemical-balancer 저장소를 Public으로 만들고 이 폴더 안의 파일과 static, docs 폴더를 저장소 루트에 올립니다. 개인 정보와 비밀 키는 올리지 않습니다.
2. Render Dashboard에서 New > Web Service, GitHub 저장소를 선택합니다. Language Python 3, Instance Free, Build Command `pip install -r requirements.txt`, Start Command `uvicorn app:app --host 0.0.0.0 --port $PORT --workers 1`, Health Check Path `/healthz`, Environment Variable `DISABLE_OLLAMA=1`, `PYTHON_VERSION=3.13.5`. 또는 Blueprint로 render.yaml을 사용합니다.
3. 실제로 발급된 Render URL을 확인합니다. GitHub에서 docs/index.html의 REPLACE_WITH_RENDER_URL을 그 주소로 바꾸고 저장합니다.
4. GitHub 저장소 Settings > Pages > Deploy from a branch > main > /docs > Save. 발급된 GitHub Pages 주소를 확인하고 계산기 열기 버튼을 테스트합니다.
5. Google Search Console에서 URL 접두어 속성으로 GitHub Pages 주소를 등록합니다. HTML 파일 인증 방법을 선택하면 제공된 파일을 docs 폴더에 올립니다. 인증 후 URL 검사에서 색인 생성 요청을 누릅니다.

Render URL 직접 색인도 시도할 수 있습니다. HTML 태그 인증값은 Render 환경변수 GOOGLE_SITE_VERIFICATION에 넣으면 됩니다. Render는 RENDER_EXTERNAL_URL을 사용하여 robots.txt, sitemap.xml, canonical을 생성합니다. 무료 서버의 유휴 상태에서 robots.txt가 차단될 수 있어 소개 페이지를 별도로 제공합니다.

제한: Render 무료 플랜의 사용량 제한 및 유휴 종료, 임시 저장소, CPU/RAM 제한이 있습니다. 공개 서버에서 Ollama는 비활성화합니다. 전문 물성 조회는 유지하지만 자료 부족, 외부 서비스 제한, 네트워크 장애가 있을 수 있습니다. 사용자가 많으면 추가적인 보안·트래픽 제한·검토가 필요합니다. Google 색인과 검색 순위는 보장되지 않습니다.
