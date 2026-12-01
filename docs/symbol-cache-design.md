# 자체 심볼 캐시 설계

상태: 초안 (2026-12-01). 구현 전이며, "확인한 사실"은 이 날짜에 직접 확인했습니다.

## 배경과 목표

지금은 Chrome 버전마다 Windhawk가 `chrome.dll.pdb`를 받습니다. 다운로드는 약 1.1 GB, 디스크는 약 5.4~6 GB입니다. 모드에 필요한 것은 심볼 17개의 주소뿐입니다.

- **목표:** Chrome Stable·Beta 사용자가 PDB 대신 몇 KB짜리 캐시 파일만 받게 합니다. 처음 실행할 때부터 4초 대기 시간 안에 효과를 적용합니다.
- **비목표:** Dev·Canary 지원(이 채널들은 지금처럼 PDB로 처리), PDB 없이 주소 찾기(패턴 검색), 상류 공식 캐시 대체.

## 확인한 사실

### Windhawk 엔진 (1.7.3, `ramensoftware/windhawk` `src/windhawk/engine/mod.cpp`)

- `HookSymbols`는 **로컬 캐시 → 온라인 캐시 → PDB** 순서로 찾습니다. 온라인 캐시에서 모든 심볼이 풀리면 PDB를 건드리지 않고, 결과를 로컬 캐시에 저장합니다.
- `WH_HOOK_SYMBOLS_OPTIONS.onlineCacheUrl`
  - `NULL`: 카탈로그 모드면 `https://ramensoftware.github.io/windhawk-mod-symbol-cache/<mod-id>/`를 씁니다. 공식 캐시는 Winbindex·Microsoft 심볼 서버의 Windows 바이너리만 만들기 때문에 `chrome.dll`은 항상 404입니다.
  - `L""`: 온라인 캐시를 쓰지 않습니다.
  - 그 외: `<URL>/<키>.txt`를 받습니다(끝에 `/`가 없으면 엔진이 붙입니다). 모드 ID는 붙지 않습니다.
- 키는 `pdb_<GUID 32자리 대문자 hex><age 소문자 hex>`입니다. 이 PC의 Chrome 158.0.8127.37은 `pdb_DE57ACB5DDEEFF094C4C44205044422E1`입니다. Google 심볼 서버 경로의 ID와 같은 값입니다.
- 파일 내용은 `1#<주석1>#<주석2>#<심볼>#<RVA>#<심볼>#<RVA>…`입니다.
  - RVA는 **10진수**입니다.
  - 주석 두 칸은 엔진이 무시하며, `#`를 넣으면 안 됩니다.
  - 주소가 빈 심볼은 "없는 심볼"로 처리됩니다(optional 후킹에만 의미가 있고, 이 모드는 17개 모두 optional).
  - **파일에 없는 심볼**이 하나라도 있으면 엔진은 PDB 단계로 넘어갑니다.
  - 심볼 문자열은 `SYMBOL_HOOK`에 적은 문자열과 그대로 비교합니다. 그래서 데코레이트된 이름(`noUndecoratedSymbols = TRUE`)도 그대로 쓸 수 있습니다.
- 엔진의 캐시 검증은 "오프셋 < 이미지 크기" 하나뿐입니다. 그 밖의 신뢰는 캐시 운영자 몫입니다.
- 온라인 캐시 서버에 연결하지 못하면, 세션이 시작되고 30초 동안 5초 간격으로 다시 시도합니다. 404는 바로 "없음"으로 처리합니다.
- **실패 억제:** 온라인 캐시와 PDB가 모두 실패하면 실패 기록을 남깁니다. 그 뒤 프로세스 시작 시 로드에서는 **4시간**, 모드를 다시 켠 경우에는 1분 동안 재시도하지 않습니다(로깅을 켜면 억제하지 않음).

### Chrome 빌드와 심볼 얻기

- **배포 중인 버전:** `https://versionhistory.googleapis.com/v1/chrome/platforms/win64/channels/<stable|extended|beta>/versions/all/releases?filter=endtime=none`. 단계 배포 중에는 여러 버전이 함께 나옵니다(예: Stable 158.0.8127.89와 158.0.8127.37).
- **설치 파일:** Omaha(`POST https://tools.google.com/service/update2`, 프로토콜 3.0, appid `{8A69D345-D564-463C-AFF1-A69D9E530F96}`)
  - `ap="x64-stable-multi-chrome"`: 최신 Stable. `<updatecheck targetversionprefix="158.0.8127.37"/>`로 **정확한 이전 버전도 받을 수 있습니다.**
  - `ap="x64-beta-multi-chrome"`: 최신 Beta(159.0.8154.33).
  - 응답에는 `<버전>_chrome_installer_uncompressed.exe`(약 536 MB)의 URL, 크기, `hash_sha256`이 들어 있습니다.
  - **Extended Stable은 아직 방법을 못 찾았습니다.** `ap="x64-extended-multi-chrome"`만 보내면 Stable 158이 오고, `targetversionprefix="156."`을 붙이면 versionhistory에 나온 156.0.8078.108·.114가 아니라 156.0.8078.80이 옵니다.
- **PDB:** `https://chromium-browser-symsrv.commondatastorage.googleapis.com/chrome.dll.pdb/<ID>/chrome.dll.pdb`
  - gzip으로 저장돼 있습니다(전송 1.09 GB, 풀면 약 5.8 GB). Range 요청은 받지 않습니다.
  - 158.0.8127.37의 PDB는 Stable 배포(11-24)보다 먼저(11-12) 올라와 있었습니다.
  - 버킷 목록 조회는 열려 있지만 Canary·Dev·Chromium 빌드가 모두 섞여 있고 버전 정보가 없습니다. 같은 버킷의 `chrome.dll/<timestamp><size>/` 바이너리도 키를 알려면 바이너리가 먼저 필요합니다. 그래서 버전에서 GUID를 알아내려면 설치 파일이 필요합니다.

### 상류 선례

- `brave-acrylic`이 같은 구조를 씁니다. Brave의 `chrome.dll`용으로 작성자가 호스팅하는 캐시(`https://raw.githubusercontent.com/bardelyne/brave-acrylic/symbol-cache/<namespace>`)를 `onlineCacheUrl`로 지정하고, GitHub Actions로 새 Brave 버전마다 캐시 파일을 만듭니다. README에 "author-hosted cache, not an official Windhawk service"라고 밝히고, PDB 폴백은 기본으로 꺼 둡니다.
- 상류 `pr_validation.py`는 `onlineCacheUrl`을 "manual inspection" 검토 항목으로 표시합니다. 오류는 아닙니다. 관리자가 허용한 모드는 `MOD_ONLINE_CACHE_URL_TARGETS`에 들어가며, 지금은 `'brave-acrylic': {'chrome.dll'}` 등이 있습니다.

## 구성

```
GitHub Actions (main 브랜치, 매시간 cron + 수동 실행)
  1. versionhistory에서 Stable·Beta의 배포 중인 버전 목록을 받는다
  2. symbol-cache 브랜치의 index.json에 이미 있는 버전은 건너뛴다
  3. 새 버전마다:
     a. Omaha에서 설치 파일 URL·sha256을 받고, 내려받아 sha256을 확인한다
     b. 설치 파일에서 chrome.dll을 꺼낸다
     c. chrome.dll의 CodeView에서 PDB ID(GUID+age)를 읽는다
     d. 심볼 서버에서 PDB를 받아 풀고, PDB 정보 스트림의 GUID·age가 같은지 확인한다
     e. 모드 소스의 심볼 목록으로 공개 심볼(S_PUB32)을 찾아 RVA를 계산한다
     f. 검증(아래)을 통과하면 <namespace>/pdb_<ID>.txt를 쓴다
  4. symbol-cache 브랜치에 커밋·push한다 (Actions 토큰만 쓰기 권한)

Windhawk (사용자 PC)
  로컬 캐시 → https://raw.githubusercontent.com/shiinamachi/wh-chrome-acrylic-titlebar/symbol-cache/<namespace>/pdb_<ID>.txt
            → (폴백이 켜져 있으면) Google 심볼 서버에서 PDB
```

### 호스팅

이 저장소의 고아 브랜치 `symbol-cache`에 두고 `raw.githubusercontent.com`으로 제공합니다.

- `brave-acrylic`과 같은 방식이라 Pages 설정이 필요 없습니다.
- 생성된 데이터가 `main` 이력에 섞이지 않습니다.
- 파일 하나가 1~2 KB라 저장소 크기 부담이 없습니다.

### namespace

캐시 파일은 모드가 요청하는 심볼 목록과 정확히 맞아야 합니다. 빠진 심볼이 있으면 PDB로 넘어갑니다. 그래서 **심볼 목록 버전**을 namespace(`s1`, `s2`…)로 둡니다.

- 모드 소스에 `kSymbolCacheUrl = L"…/symbol-cache/s1"`처럼 namespace를 넣습니다.
- `main`의 `tools/symbol-cache/namespaces.json`에 namespace별 심볼 목록 출처(그 namespace를 쓰는 모드 소스의 git ref)를 적습니다.
- 심볼을 추가·삭제·변경하는 커밋은 namespace도 올립니다. CI는 모드 소스의 심볼 목록 해시와 현재 namespace에 기록된 해시를 비교해서, 다르면 실패합니다.
- 워크플로는 최근 두 namespace를 함께 생성합니다. 모드를 아직 업데이트하지 않은 사용자를 위해서입니다.

심볼 목록은 상류 공식 캐시와 같은 `extract_mod_symbols.py`로 뽑는 것을 우선 검토합니다. 이 파일에서 제대로 동작하지 않으면 `chromeDllHooks` 블록의 `{L"?…"}` 문자열을 읽습니다.

### 캐시 파일 예

```
1#chrome-158.0.8127.37#gen-<생성 커밋 7자리>#?ShouldWindowContentsBeTransparent@BrowserDesktopWindowTreeHostWin@@EEBA_NXZ#123456789#…
```

### 검증 (CI)

하나라도 실패하면 그 빌드의 파일을 만들지 않고 워크플로를 실패시킵니다. 실패 알림은 GitHub 기본 메일로 받습니다. 파일이 없으면 사용자는 지금과 같은 PDB 경로로 갑니다.

1. 설치 파일 sha256이 Omaha 응답과 같다.
2. `chrome.dll`의 파일 버전이 대상 버전과 같다.
3. PDB의 GUID·age가 `chrome.dll`의 CodeView와 같다.
4. 각 심볼에 대해:
   - 같은 이름의 공개 심볼이 정확히 하나 있다.
   - RVA가 실행 가능한 섹션(`IMAGE_SCN_MEM_EXECUTE`) 안에 있다.
   - **같은 RVA를 가진 다른 공개 심볼이 없다(ICF).** "Chrome 후킹 원칙"의 ICF 확인을 모든 새 버전에 자동으로 하는 셈입니다.
5. 공개 심볼에 없는 이름은 빈 주소로 적습니다(PDB로 찾았어도 같은 결론). 필수 심볼 3개 중 하나라도 없으면 파일은 만들지만, Chrome 변경을 알리도록 워크플로를 실패로 표시합니다.

### 모드 변경

- `options.onlineCacheUrl`에 캐시 URL을 넣습니다. `noUndecoratedSymbols = TRUE`는 그대로 둡니다.
- 설정:
  - 새 설정 `symbolCache` ("Use the online symbol cache", 기본 켜짐). 끄면 `onlineCacheUrl = L""`.
  - 기존 `downloadSymbols`는 ID를 유지해 사용자 선택을 보존하고, 이름을 "Download full symbols from Google if needed"처럼 바꿉니다. 기본값은 아래 "결정할 것" 참고.
- **주소 검증:** 이 모드의 `SYMBOL_HOOK`은 주소만 받고(`hookFunction = nullptr`) 후킹은 모드가 직접 합니다. 그래서 후킹하기 전에 각 주소가 `chrome.dll`의 실행 가능한 섹션 안에 있는지 확인하고, 아니면 Chrome을 건드리지 않습니다. 엔진의 범위 검사보다 좁게 막는 장치입니다.
- README·설정 설명: 작성자가 운영하는 캐시라는 점, GitHub가 IP와 Chrome 빌드 ID를 본다는 점, 첫 실행부터 효과가 적용된다는 점, 캐시가 없을 때의 동작을 씁니다.

### 상류 배포

- PR 검증에 `onlineCacheUrl` 검토 항목이 하나 추가됩니다. PR 본문에 `brave-acrylic`과 같은 구조라는 점을 적고, `MOD_ONLINE_CACHE_URL_TARGETS`에 `'chrome-acrylic-titlebar': {'chrome.dll'}` 추가를 요청합니다.
- 캐시 주소는 모드 소스에 고정되므로, 배포 후에 호스팅 위치를 바꾸려면 새 버전이 필요합니다.

## 신뢰와 보안

캐시 파일의 주소는 그대로 후킹 대상이 됩니다. 캐시를 쓸 수 있는 사람은 Chrome 프로세스를 망가뜨리거나 장악할 수 있습니다.

- `symbol-cache` 브랜치에는 워크플로의 `GITHUB_TOKEN`(`contents: write`, 발행 job에만)만 씁니다. 생성 job은 `contents: read`로 실행합니다.
- 서드파티 Action은 커밋 SHA로 고정합니다.
- 모드 쪽 실행 섹션 검사는 구조적인 오류를 막을 뿐, 운영자를 인증하지는 않습니다. README에 이 점을 숨기지 않습니다.

## 운영 비용

- 새 빌드 하나에 설치 파일 536 MB와 PDB 1.09 GB를 받고, 디스크는 약 7 GB를 씁니다. `ubuntu-24.04` 러너의 여유 공간(약 14 GB)에 들어갑니다(실측 필요).
- Stable·Beta는 보통 각각 주 1회 안팎이라, 무거운 실행은 주 몇 번입니다. 매시간 cron은 versionhistory 조회만 하고 끝납니다.
- 공개 저장소라 Actions 비용은 없습니다.

## 지연과 실패 억제

새 Chrome 버전이 배포되고 워크플로가 파일을 올리기까지 최대 약 1시간이 걸립니다. 그 사이에 새 버전으로 Chrome을 시작한 사용자는 이렇게 됩니다.

- 폴백이 켜져 있으면 지금처럼 PDB를 받습니다.
- 폴백이 꺼져 있으면 효과 없이 시작하고, 엔진의 실패 억제 때문에 **최대 4시간** 다시 시도하지 않습니다. README에는 "Windhawk에서 모드를 껐다 켜면 1분 뒤 다시 시도한다"고 안내합니다.

## 결정할 것

1. **Google 폴백 기본값:** 꺼짐(용량 문제 해결 우선, `brave-acrylic`과 같음, Dev·Canary 사용자는 직접 켬) 또는 켜짐(지금 동작 유지, 새 버전 직후 일부 사용자는 PDB를 받음). 추천은 꺼짐입니다.
2. **Extended Stable 지원 여부:** 얻는 방법을 찾기 전에는 Stable·Beta만 지원하고, Extended는 폴백으로 처리합니다.

## 확인할 것

1. `_chrome_installer_uncompressed.exe` 안의 구조와 `chrome.dll` 추출 방법(이전의 `chrome.7z` → `Chrome-bin/<버전>/chrome.dll` 구조인지).
2. 표준 라이브러리만 쓰는 Python PDB(MSF) 리더가 5.8 GB PDB에서 걸리는 시간과 메모리.
   - 필요한 스트림만 읽습니다: PDB 정보, DBI, 섹션 헤더, 심볼 레코드.
   - 이 PC의 PDB로 시험합니다(무거운 작업 잠금 사용).
   - 결과는 Windhawk가 이미 저장한 로컬 캐시 값(`ModsWritable\<mod>\SymbolCache`)과 비교합니다.
3. 404 응답을 `raw.githubusercontent.com`이 얼마나 캐시하는지(배포 직후 지연에 영향).
4. `extract_mod_symbols.py`가 이 모드 파일에서 17개 심볼을 그대로 뽑는지.

## 구현 순서

각 단계는 따로 커밋합니다.

1. `tools/symbol-cache/pdb_publics.py`: PDB 리더 + 이 PC의 PDB로 결과 검증
2. `tools/symbol-cache/build_cache.py`: 버전 조회, Omaha, 추출, 검증, 파일 쓰기(로컬에서 한 버전으로 시험)
3. `.github/workflows/symbol-cache.yml` + `symbol-cache` 브랜치 생성, 현재 Stable·Beta 파일 생성
4. 모드: `onlineCacheUrl`, 설정, 주소 검증
5. README·안내문·설정 설명, `AGENTS.md`의 구현 개요와 릴리즈 절차(namespace 확인) 갱신
6. 실제 Chrome 확인: PDB 폴더를 치운 상태에서 캐시만으로 효과가 적용되는지 확인
