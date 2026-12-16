# 자체 심볼 캐시 설계

상태: 초안 (2026-12-01). 구현 전이며, "확인한 사실"은 이 날짜에 직접 확인했습니다.

결정 (2026-12-01): **모드는 Google 심볼 서버에서 PDB를 받지 않습니다.** 주소는 자체 캐시에서만 받고, 폴백은 두지 않습니다.

결정 변경 (2026-12-04): Omaha가 주지 않는 단계 배포 빌드는 **Chromium 심볼 서버의 `chrome.dll`**로 만듭니다(아래 "단계 배포 빌드"). 2026-12-01에는 받아들이기로 했지만, 158.0.8127.107·.91·.38·.88이 각각 Stable 사용자의 약 25%에게 배포됐고, 작성자의 PC도 .107이어서 효과가 나타나지 않았습니다.

결정 변경 (2026-12-03): 상류 메인테이너가 1.1.0 PR(ramensoftware/windhawk-mods#8226)에서 캐시에 없는 빌드를 위해 Chrome 심볼 서버 폴백을 남기라고 요청했습니다. 그래서 **켤 수 있는 폴백(`googleSymbolsFallback`, 기본 꺼짐)**을 둡니다. Brave Acrylic의 `allowBraveSymbolServerFallback`과 같은 방식입니다. 기본 동작에서는 여전히 PDB를 받지 않습니다.

## 배경과 목표

지금은 Chrome 버전마다 Windhawk가 `chrome.dll.pdb`를 받습니다. 다운로드는 약 1.1 GB, 디스크는 약 5.4~6 GB입니다. 모드에 필요한 것은 심볼 17개의 주소뿐입니다.

- **목표:** 기본 설정에서는 어떤 사용자도 PDB를 받지 않게 합니다. Chrome Stable·Beta 사용자는 몇 KB짜리 캐시 파일만 받고, 처음 실행할 때부터 4초 대기 시간 안에 효과가 적용됩니다.
- **비목표:** Dev·Canary 지원, PDB 없이 주소 찾기(패턴 검색), 상류 공식 캐시 대체.
- **대가:** 캐시가 없는 빌드(Dev·Canary, 아직 방법이 없는 Extended Stable, 배포 직후 파일이 올라가기 전의 새 버전)에서는 폴백을 켜지 않는 한 모드가 동작하지 않습니다. Chrome은 원래대로 동작합니다.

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
- **PDB 단계:** `symbolServer = L""`이면 검색 경로가 `srv*<Symbols 폴더>*`가 되어(`symbol_enum.cpp`의 `GetSymbolsSearchPath`) 상위 서버 없이 로컬 Symbols 폴더만 봅니다. `NULL`이면 Microsoft 심볼 서버를 씁니다. 지금 모드의 "Download symbols from Google" 끔 상태가 이 경로입니다.
- **실패 억제:** 온라인 캐시와 PDB가 모두 실패하면 실패 기록을 남깁니다. 그 뒤 프로세스 시작 시 로드에서는 **4시간**, 모드를 다시 켠 경우에는 1분 동안 재시도하지 않습니다(로깅을 켜면 억제하지 않음).

### Chrome 빌드와 심볼 얻기

- **배포 중인 버전:** `https://versionhistory.googleapis.com/v1/chrome/platforms/win64/channels/<stable|extended|beta>/versions/all/releases?filter=endtime>(7일 전)`. 단계 배포 중에는 여러 버전이 함께 나옵니다(예: Stable 158.0.8127.89와 158.0.8127.37). `endtime>`는 아직 배포 중인 릴리스도 돌려줍니다. Chrome은 다시 시작할 때까지 이전 빌드로 돌기 때문에, 배포가 끝난 지 7일이 안 된 빌드도 만듭니다(처음에는 `endtime=none`이었습니다).
- **설치 파일:** Omaha(`POST https://tools.google.com/service/update2`, 프로토콜 3.0, appid `{8A69D345-D564-463C-AFF1-A69D9E530F96}`)
  - `ap="x64-stable-multi-chrome"`: 최신 Stable. `<updatecheck targetversionprefix="158.0.8127.37"/>`로 **정확한 이전 버전도 받을 수 있습니다.**
  - `ap="x64-beta-multi-chrome"`: 최신 Beta(159.0.8154.33).
  - 응답에는 `<버전>_chrome_installer_uncompressed.exe`(약 536 MB)의 URL, 크기, `hash_sha256`이 들어 있습니다.
  - **Extended Stable은 아직 방법을 못 찾았습니다.** `ap="x64-extended-multi-chrome"`만 보내면 Stable 158이 오고, `targetversionprefix="156."`을 붙이면 versionhistory에 나온 156.0.8078.108·.114가 아니라 156.0.8078.80이 옵니다.
  - **업데이트 코호트 전용 빌드도 받을 수 없습니다.** versionhistory의 Stable 목록에는 `fractionGroup`이 다른 두 묶음이 있었습니다(2026-12-01).
    - 155: 158.0.8127.89 100%
    - 156: .37 49.5%, .38 24.75%, .88 24.75%, .90 0.5%, 159.0.8154.33 0.5%, 그리고 비율 0인 159.0.8154.34와 157.0.8103.81
    - `targetversionprefix`로 정확한 버전을 요청해도, 채널(`ap`)을 바꿔도 .38·.88·.90은 `noupdate`였습니다. .37과 159.0.8154.33은 받을 수 있습니다(159.0.8154.33은 Beta 빌드와 같은 PDB ID).
    - 2026-12-04에도 같았습니다. 25%로 배포된 .107·.91도 버전을 지정하면 `noupdate`였습니다.
    - 버전을 지정하지 않은 업데이트 확인(`version`에 이전 버전)은 약 85%가 `info="bandwidth limit"`인 `noupdate`이고, 나머지는 주 빌드(.108, 99%)만 줬습니다. 약 1,000번 중 0.5% 빌드 .109는 한 번도 나오지 않았습니다. `installsource="ondemandupdate"`는 제한 없이 응답하지만 코호트가 "Stable Installs & Version Pins"로 바뀌어 주 빌드만 줍니다. 그래서 무작위 요청으로 단계 배포 빌드를 모으는 방법은 쓰지 않습니다.
    - 이런 빌드는 아래 "단계 배포 빌드"처럼 심볼 서버의 `chrome.dll`로 만듭니다. 비율 0인 빌드는 아예 보지 않습니다.
- **PDB:** `https://chromium-browser-symsrv.commondatastorage.googleapis.com/chrome.dll.pdb/<ID>/chrome.dll.pdb`
  - gzip으로 저장돼 있습니다(전송 1.09 GB, 풀면 약 5.8 GB). Range 요청은 받지 않습니다.
  - 158.0.8127.37의 PDB는 Stable 배포(11-24)보다 먼저(11-12) 올라와 있었습니다.
  - 버킷 목록 조회는 열려 있지만 Canary·Dev·Chromium 빌드가 모두 섞여 있고 버전 정보가 없습니다. 그래서 버전에서 GUID를 알아내려면 설치 파일이 필요합니다.
  - 같은 버킷에 `chrome.dll/<PE timestamp 8자리><SizeOfImage>/chrome.dll` 바이너리도 있습니다. 키가 빌드 시각 순이라 최근 것만 목록으로 받을 수 있습니다. 최근 21일 동안 547개(하루 약 26개, 아키텍처·구성별)였고, 바이너리는 gzip으로 130~230 MB입니다.

### 단계 배포 빌드 (2026-12-04 확인)

Omaha가 주지 않는 빌드도 심볼 서버에 `chrome.dll`이 있습니다. 어느 키인지는 버전에서 바로 계산할 수 있습니다.

- **PE timestamp = 그 버전 태그 커밋 시각 + 패치 번호(초).** 태그 커밋 시각은 `https://chromium.googlesource.com/chromium/src/+/refs/tags/<버전>?format=JSON`의 `committer.time`입니다(UTC, 앞에 `)]}'`가 붙습니다).
  - 158.0.8127.107: 태그 23:13:45 + 107초 = 23:15:32 = `6B0E0394`. .108·.109·.110은 같은 커밋 시각(23:27:17)에 108·109·110초를 더한 `6B0E06C1`·`06C2`·`06C3`입니다.
  - .37·.38·.88~.91, 159.0.8154.33·.58, 160.0.8195.7에서도 모두 맞았습니다.
- 그 timestamp로 목록을 조회하면(`https://storage.googleapis.com/storage/v1/b/chromium-browser-symsrv/o?prefix=chrome.dll/<timestamp>`) x86·arm64·x64 세 개가 나옵니다. 확인한 빌드에서는 x64의 SizeOfImage가 가장 컸습니다(158: `1130e000`·`11b91000`·`12fc0000`).
- `6B0E039412fc0000`을 받아 보니 PDB ID가 작성자 PC의 .107 `chrome.dll`과 같았습니다(`3626FC59C80C5FFA4C4C44205044422E1`). 배포가 끝난 뒤에도 받을 수 있습니다.
- 생성기는 Omaha가 `noupdate`이면 이 방법으로 바꿉니다. SizeOfImage가 큰 것부터 파일 앞부분(압축을 푼 4 KB)의 PE 헤더만 받아 아키텍처를 보고, x64만 전체를 받습니다. x64이고 timestamp·SizeOfImage가 키와 같으며 버전 리소스(`VS_FIXEDFILEINFO`)가 요청한 버전과 같은 파일을 씁니다. 버전이나 SizeOfImage가 다르면 실패로 표시합니다. 목록에 없거나 x64가 아직 없으면 건너뛰고 다음 실행에서 다시 봅니다. 세 아키텍처는 몇 시간씩 간격을 두고 따로 올라옵니다. 159.0.8154.107은 배포 시작 하루 뒤에도 arm64(`6B20779911e14000`)만 있었습니다.
- 설치 파일과 달리 비교할 sha256이 없습니다. HTTPS, gzip CRC, 위 세 가지 확인, 그리고 PDB의 GUID·age 일치로 대신합니다.

### Helium (2026-12-05 확인, 이슈 #1)

[Helium](https://github.com/imputnet/helium-windows)은 Chromium 기반 브라우저로, Windows 빌드도 `chrome.exe`·`chrome.dll`이라는 이름을 그대로 씁니다. 그래서 `@include chrome.exe`로 모드가 이미 로드되고, 캐시 키(PDB ID)도 빌드마다 달라 Chrome 파일과 같은 namespace에 함께 둘 수 있습니다.

- **릴리스:** `imputnet/helium-windows`의 GitHub 릴리스. 모두 `prerelease`로 올라왔다가 나중에 바뀝니다(`imputnet/immutable-release`). 릴리스 노트 끝에 그 빌드를 만든 Actions run 주소(`https://github.com/imputnet/helium-windows/actions/runs/<id>`)가 있습니다.
- **Chromium 기반:** 0.22.7.1은 Chromium 158.0.8127.107입니다(`imputnet/helium`의 `chromium_version.txt`). 0.22.7.1로 만든 캐시 파일에서 모드의 21개 심볼 중 `CustomFloatingCorner::OnPaint`만 없습니다. Helium 패치(`ui/layout/vertical.patch`, `ui/fix-layout-separators.patch`)가 `CustomFloatingCorner`를 쓰는 곳을 모두 지워 함수가 링크되지 않습니다. 그래서 모드는 이 심볼을 선택 사항으로 두고, 없으면 모서리 후킹만 빼고 세로 탭 기능을 켭니다. Helium의 세로 탭 줄도 Chrome처럼 `CustomCornersBackground`(`PaintPath`)로 칠합니다. Helium의 `native-frame-materials` 패치는 macOS에서만 켜집니다. Helium 0.22.6.1 PDB에는 1.2.0에서 더한 `CustomCornersBackground::SetUseBackgroundBlur`도 없습니다(쓰는 곳이 없어 링크되지 않음). 그래서 Helium에서는 페이지 위로 펼쳐진 세로 탭이 흐림 없이 반투명하게만 보입니다. 또 Helium은 가로 탭 줄(`HorizontalTabStripRegionViewOld/New`)에 프레임 색 배경(`ThemedBackground`)을 더하는데(`ui/frame-background.patch`), 모드는 이 배경을 칠하지 않습니다.
- **`chrome.dll`:** 릴리스 파일 `helium_<버전>_x64-windows.zip`(약 205 MB)의 `helium_<버전>_x64-windows/chrome.dll`(압축 약 140 MB). 파일 버전 리소스는 Chromium 버전이 아니라 **Helium 버전**(0.22.7.1)입니다. 설치 파일(`-installer.exe`)도 같은 빌드입니다.
- **PDB:** 그 run의 아티팩트 `helium-windows-x86_64-symbols`(약 1.5 GB zip, `out/Default`의 `*.pdb`·`*.exe`·`*.dll`)에 `chrome.dll.pdb`가 있습니다. 압축 473 MB, 풀면 1.9 GB로 Chrome PDB(5.8 GB)보다 작습니다. **보관 기간은 4일**입니다.
- 아티팩트 다운로드는 공개 저장소라도 GitHub 토큰이 있어야 합니다. API(`/actions/artifacts/<id>/zip`)는 302로 Azure Blob의 서명 주소(10분 유효)를 돌려주고, 릴리스 파일은 `release-assets.githubusercontent.com`의 서명 주소(약 30분 유효)로 보냅니다. 둘 다 **Range 요청**을 받아서, zip의 중앙 디렉터리만 읽고 필요한 파일 하나만 받을 수 있습니다. 전체 1.7 GB 대신 약 610 MB를 받습니다.

생성기:

- namespace 설정에 `"helium": true`가 있을 때만 만듭니다. `s4`(1.2.0)부터입니다. `s2`와 `s3`는 배포 전에 심볼 목록이 바뀌어 각각 다음 namespace로 바꿨고, 어떤 배포도 쓰지 않아 설정에서 지웠습니다. 1.1.0(`s1`)은 Helium에서 확인하지 않았으므로 파일을 주지 않습니다.
- 7일 안에 게시된 릴리스(초안 제외, prerelease 포함)마다 릴리스 노트에서 run ID를 찾고, 릴리스 zip에서 `chrome.dll`을, 아티팩트에서 `chrome.dll.pdb`를 Range 요청으로 꺼냅니다(`tools/symbol-cache/helium.py`). zip의 CRC-32, `chrome.dll`이 x64이고 파일 버전이 릴리스 버전과 같은지, PDB의 GUID·age가 `chrome.dll`과 같은지 확인합니다. 그 뒤 검증과 파일 쓰기는 Chrome과 같습니다. 파일 주석은 `helium-<버전>`, `index.json`의 채널은 `helium`입니다.
- 서명 주소가 만료되면(403) 주소를 한 번 다시 받아 이어 읽습니다.
- 아티팩트가 만료됐거나 없으면 단계 배포 빌드처럼 건너뛰고 로그만 남깁니다. 30분마다 돌기 때문에, 워크플로가 4일 넘게 멈추지 않는 한 놓치지 않습니다.
- 릴리스 노트에 run 주소가 없거나 x64 zip이 없으면 실패로 표시합니다. 릴리스 형식이 바뀐 것이라 확인이 필요합니다.
- 워크플로는 `GITHUB_TOKEN`(Actions 토큰)을 넘깁니다.
- 신뢰: Helium 빌드는 Helium 저장소의 Actions가 만든 파일입니다. 주소는 그 PDB에서 계산하므로, 캐시를 믿는 범위가 Chrome의 Google 공식 빌드에서 Helium의 릴리스와 Actions 아티팩트까지 넓어집니다.

### 상류 선례

- `brave-acrylic`이 같은 구조를 씁니다. Brave의 `chrome.dll`용으로 작성자가 호스팅하는 캐시(`https://raw.githubusercontent.com/bardelyne/brave-acrylic/symbol-cache/<namespace>`)를 `onlineCacheUrl`로 지정하고, GitHub Actions로 새 Brave 버전마다 캐시 파일을 만듭니다. README에 "author-hosted cache, not an official Windhawk service"라고 밝히고, PDB 폴백은 기본으로 꺼 둡니다.
- 상류 `pr_validation.py`는 `onlineCacheUrl`을 "manual inspection" 검토 항목으로 표시합니다. 오류는 아닙니다. 관리자가 허용한 모드는 `MOD_ONLINE_CACHE_URL_TARGETS`에 들어가며, 지금은 `'brave-acrylic': {'chrome.dll'}` 등이 있습니다.

## 구성

```
GitHub Actions (main 브랜치, 30분마다 cron + 수동 실행)
  1. versionhistory에서 Stable·Beta의 배포 중이거나 7일 안에 배포가 끝난 버전 목록을 받는다
  2. symbol-cache 브랜치의 index.json에 이미 있는 버전은 건너뛴다
  3. 새 버전마다:
     a. Omaha에서 설치 파일 URL·sha256을 받고, 내려받아 sha256을 확인한다
        (Omaha가 주지 않는 단계 배포 빌드는 심볼 서버에서 chrome.dll을 받는다)
     b. 설치 파일에서 chrome.dll을 꺼낸다
     c. chrome.dll의 CodeView에서 PDB ID(GUID+age)를 읽는다
     d. 심볼 서버에서 PDB를 받아 풀고, PDB 정보 스트림의 GUID·age가 같은지 확인한다
     e. 모드 소스의 심볼 목록으로 공개 심볼(S_PUB32)을 찾아 RVA를 계산한다
     f. 검증(아래)을 통과하면 <namespace>/pdb_<ID>.txt를 쓴다
  4. symbol-cache 브랜치에 커밋·push한다 (Actions 토큰만 쓰기 권한)

Windhawk (사용자 PC)
  로컬 캐시 → https://raw.githubusercontent.com/shiinamachi/wh-chrome-acrylic-titlebar/symbol-cache/<namespace>/pdb_<ID>.txt
            → 로컬 Symbols 폴더에 이미 있는 PDB (다운로드 없음)
            → 모두 없으면 효과 없이 동작
```

### 워크플로

- `.github/workflows/symbol-cache.yml`: 매시 11분·41분 예약 실행과 수동 실행(`channel`, `version` 입력으로 특정 빌드만 다시 만들기).
  - `build` job(`contents: read`): `main`과 `symbol-cache`를 체크아웃하고, `config.json`의 namespace마다 `build_cache.py`를 돌립니다. 결과 폴더는 항상 아티팩트로 올립니다. 빌드 하나가 실패해도 다른 빌드의 파일은 올라가도록 이 단계는 `continue-on-error`이고, 성공 여부는 job 출력으로 넘깁니다.
  - `publish` job(`contents: write`): 아티팩트를 `symbol-cache` 브랜치에 복사해, 바뀐 것이 있으면 `github-actions[bot]`으로 커밋·push합니다. 빌드에 문제가 있었으면 마지막에 실패해서 알림이 오게 합니다.
  - `concurrency`로 한 번에 하나만 돌게 합니다.
- `.github/workflows/symbol-cache-tests.yml`: `tools/symbol-cache/`나 모드 파일이 바뀌면 단위 테스트를 돌리고, 모드의 심볼 목록이 마지막 namespace의 해시와 같은지 확인합니다.
- 이전 namespace는 `config.json`의 `modRef`(그 namespace를 쓰는 배포 태그)에서 모드 소스를 꺼내 만듭니다. `modRef`가 없으면 `main`의 모드 파일을 씁니다. namespace마다 설치 파일과 PDB를 따로 받으므로, 두 namespace가 함께 있는 동안은 다운로드가 두 배가 됩니다.
- 공개 저장소의 예약 워크플로는 60일 동안 저장소 활동이 없으면 GitHub가 꺼 버립니다. 봇이 `symbol-cache`에 커밋하는 것이 활동으로 인정되는지는 확인하지 못했습니다. 꺼지면 캐시가 멈추므로, 운영하면서 지켜봐야 합니다.

### 호스팅

이 저장소의 고아 브랜치 `symbol-cache`에 두고 `raw.githubusercontent.com`으로 제공합니다.

- `brave-acrylic`과 같은 방식이라 Pages 설정이 필요 없습니다.
- 생성된 데이터가 `main` 이력에 섞이지 않습니다.
- 파일 하나가 1~2 KB라 저장소 크기 부담이 없습니다.

### namespace

캐시 파일은 모드가 요청하는 심볼 목록과 정확히 맞아야 합니다. 빠진 심볼이 있으면 엔진이 PDB 단계로 넘어가는데, PDB를 받지 않으므로 사실상 실패합니다. 그래서 **심볼 목록 버전**을 namespace(`s1`, `s2`…)로 둡니다.

- 모드 소스에 `kSymbolCacheUrl = L"…/symbol-cache/s1"`처럼 namespace를 넣습니다.
- `tools/symbol-cache/config.json`의 `namespaces`에 namespace별 심볼 목록 해시(SHA-256)와 필수 심볼, 모드가 후킹하지 않고 호출만 하는 심볼(`callOnly`)을 적습니다.
- 심볼을 추가·삭제·변경하는 커밋은 namespace도 올립니다. `build_cache.py`는 모드 소스의 심볼 목록 해시가 지정한 namespace의 해시와 다르면 실패합니다.
- 워크플로는 최근 두 namespace를 함께 생성합니다. 이전 namespace는 그 namespace를 쓰는 모드 소스(배포 태그)로 생성합니다. 모드를 아직 업데이트하지 않은 사용자를 위해서입니다.

심볼 목록은 `tools/symbol-cache/mod_symbols.py`가 `chromeDllHooks` 표의 `{L"?…"}` 문자열을 읽어서 만듭니다(주석 제외). 상류 `extract_mod_symbols.py`는 쓰지 않습니다. 의존성을 줄이고, 모드가 실제로 넘기는 표만 보기 위해서입니다.

### 캐시 파일 예

```
1#chrome-158.0.8127.37#gen-<생성 커밋 7자리>#?ShouldWindowContentsBeTransparent@BrowserDesktopWindowTreeHostWin@@EEBA_NXZ#123456789#…
```

### 검증 (CI)

하나라도 실패하면 그 빌드의 파일을 만들지 않고 워크플로를 실패시킵니다. 실패 알림은 GitHub 기본 메일로 받습니다. 파일이 없으면 그 빌드에서는 모드가 동작하지 않으므로, 실패는 빨리 고쳐야 할 장애로 다룹니다.

1. 설치 파일 sha256이 Omaha 응답과 같다.
2. Omaha가 준 버전이 요청한 버전과 같고, 설치 파일 안에 `Chrome-bin/<버전>/chrome.dll`이 있으며, 7z에 기록된 CRC와 맞다.
3. PDB의 GUID·age가 `chrome.dll`의 CodeView와 같다.
4. 각 심볼에 대해:
   - 같은 이름의 공개 심볼이 정확히 하나 있다.
   - RVA가 실행 가능한 섹션(`IMAGE_SCN_MEM_EXECUTE`) 안에 있다.
   - **같은 RVA를 가진 다른 공개 심볼이 없다(ICF).** "Chrome 후킹 원칙"의 ICF 확인을 모든 새 버전에 자동으로 하는 셈입니다. 단, namespace의 `callOnly`에 적은 심볼은 별칭이 있어도 로그에 남기고 파일을 만듭니다. ICF는 기계어가 같은 함수만 합치므로, 호출하거나 코드를 읽기만 하는 함수는 어느 이름으로 찾아도 결과가 같습니다. ICF가 위험한 것은 후킹할 때 무관한 함수까지 바뀌기 때문입니다. Chrome 160.0.8195.19에서 `Profile::IsIncognitoProfile`이 `Profile::IsIncognitoBranded`와 합쳐져 이 예외를 넣었습니다. 단위 테스트가 최신 namespace의 `callOnly` 심볼을 모드가 `SetFunctionHook`에 넘기지 않는지 확인합니다.
5. 공개 심볼에 없는 이름은 빈 주소로 적습니다(PDB로 찾았어도 같은 결론). 필수 심볼 3개 중 하나라도 없으면 파일은 만들지만, Chrome 변경을 알리도록 워크플로를 실패로 표시합니다.

### 모드 변경

- `options.onlineCacheUrl`에 캐시 URL을 넣습니다.
- `options.symbolServer`는 폴백 설정이 꺼져 있으면 `L""`입니다. 이미 받아 둔 PDB만 쓰고 새로 받지 않습니다. 켜져 있으면 `kChromeSymbolServer`(Chromium 심볼 서버)라서 캐시에 없는 빌드의 PDB를 받습니다. `noUndecoratedSymbols = TRUE`는 PDB를 읽을 때를 위해 그대로 둡니다.
- 설정:
  - "Use the online symbol cache"(기본 켜짐)는 1.0의 설정 키 `downloadSymbols`를 그대로 씁니다. 처음에는 새 키 `symbolCache`를 썼지만, 1.0에서 다운로드를 끈 사용자에게 다시 네트워크 접근이 켜진다는 AI 리뷰 지적에 따라 바꿨습니다. 끄면 `onlineCacheUrl = L""`이고, 이미 찾아 둔 주소(로컬 캐시)나 이미 있는 PDB로만 동작합니다.
  - "Download symbols from Google as a fallback"(`googleSymbolsFallback`, 기본 꺼짐)을 켜면 `symbolServer`에 Chromium 심볼 서버를 넣습니다. 캐시를 끈 상태에서도 PDB를 받습니다.
- 작업 스레드와 4초 대기는 PDB를 오래 받는 동안 Chrome 시작을 막지 않으려고 넣은 장치입니다. 캐시 조회도 네트워크를 쓰고 로컬 PDB 읽기도 느릴 수 있으므로 이번에는 그대로 두고, 구현 후 실제 소요 시간을 보고 다시 판단합니다.
- **주소 검증:** 이 모드의 `SYMBOL_HOOK`은 주소만 받고(`hookFunction = nullptr`) 후킹은 모드가 직접 합니다. 그래서 후킹하기 전에 각 주소가 `chrome.dll`의 실행 가능한 섹션 안에 있는지 확인하고, 아니면 Chrome을 건드리지 않습니다. 엔진의 범위 검사보다 좁게 막는 장치입니다.
- README·설정 설명:
  - 작성자가 운영하는 캐시라는 점, GitHub가 IP와 Chrome 빌드 ID를 본다는 점(Google 심볼 서버에는 더 이상 요청하지 않음)
  - 첫 실행부터 효과가 적용된다는 점, 지원하는 채널(Stable·Beta)
  - Chrome 업데이트 직후 효과가 잠시 빠질 수 있다는 점과 다시 시도하는 방법
  - "Getting started"의 다운로드 대기·재시작 절차와 "6 GB" 안내를 지우고, 예전 버전이 받아 둔 `chrome.dll.pdb` 폴더는 지워도 된다고 안내

### 상류 배포

- PR 검증에 `onlineCacheUrl` 검토 항목이 하나 추가됩니다. PR 본문에 `brave-acrylic`과 같은 구조라는 점을 적고, `MOD_ONLINE_CACHE_URL_TARGETS`에 `'chrome-acrylic-titlebar': {'chrome.dll'}` 추가를 요청합니다.
- 캐시 주소는 모드 소스에 고정되므로, 배포 후에 호스팅 위치를 바꾸려면 새 버전이 필요합니다.

## 신뢰와 보안

캐시 파일의 주소는 그대로 후킹 대상이 됩니다. 캐시를 쓸 수 있는 사람은 Chrome 프로세스를 망가뜨리거나 장악할 수 있습니다.

- `symbol-cache` 브랜치에는 워크플로의 `GITHUB_TOKEN`(`contents: write`, 발행 job에만)만 씁니다. 생성 job은 `contents: read`로 실행합니다.
- 서드파티 Action은 커밋 SHA로 고정합니다.
- 모드 쪽 실행 섹션 검사는 구조적인 오류를 막을 뿐, 운영자를 인증하지는 않습니다. README에 이 점을 숨기지 않습니다.

## 운영 비용

- 새 빌드 하나에 설치 파일 536 MB(단계 배포 빌드는 심볼 서버의 `chrome.dll` 약 145 MB)와 PDB 1.09 GB를 받고, 디스크는 약 7 GB를 씁니다. `ubuntu-24.04` 러너의 여유 공간(약 14 GB)에 들어갑니다(실측 필요).
- Stable·Beta는 보통 각각 주 1회 안팎이라, 무거운 실행은 주 몇 번입니다. 30분 주기 cron은 새 버전이 없으면 versionhistory 조회만 하고 끝납니다.
- 공개 저장소라 Actions 비용은 없습니다.

## 지연과 실패 억제

새 Chrome 버전이 versionhistory에 나타난 뒤 파일이 올라가기까지는 30분 주기 확인과 생성 시간(다운로드 약 1.6 GB와 PDB 처리)을 합쳐 1시간 안팎이 걸릴 것으로 봅니다(실측 필요). Chrome은 업데이트를 내려받은 뒤 다시 시작할 때 새 버전으로 바뀌므로, 대부분은 그 전에 파일이 준비됩니다.

그 사이에 새 버전으로 시작한 사용자는 효과 없이 Chrome을 쓰게 됩니다. 엔진의 실패 억제 때문에 **최대 4시간** 다시 시도하지 않습니다. README에는 "Windhawk에서 모드를 껐다 켜면 1분 뒤 다시 시도한다"고 안내합니다.

## 결정할 것

1. **Extended Stable:** 캐시를 만들지 못하면 Extended 사용자는 폴백을 켜야 쓸 수 있습니다. 얻는 방법을 찾을 때까지는 README에 지원하지 않는다고 적습니다.
2. ~~**코호트 전용 Stable 빌드(.38·.88 등)**~~ 결정 변경 (2026-12-04): **심볼 서버의 `chrome.dll`로 만듭니다**("단계 배포 빌드"). 버전에서 키를 계산하므로 빌드마다 바이너리 하나(약 145 MB)만 받습니다. 이전 결정 (2026-12-01): 받아들이고 README에 적습니다. 이 빌드 사용자에게는 모드가 동작하지 않습니다. 실제 사용자 비율은 알 수 없습니다(versionhistory의 비율은 묶음 안의 비율). 검토했던 대안은 심볼 서버의 최근 `chrome.dll` 바이너리를 훑어서 x64 빌드를 모두 만드는 것입니다. Canary·Dev까지 덮을 수 있지만, 바이너리를 하루 수 GB 받아야 하고 대상 빌드마다 PDB 1.1 GB를 받습니다.

## 확인할 것

1. ~~`_chrome_installer_uncompressed.exe` 안의 구조와 `chrome.dll` 추출 방법.~~ 확인함(2026-12-01, `tools/symbol-cache/sevenzip.py`).
   - 실행 파일 약 20 KB 지점부터 7z 아카이브가 그대로 들어 있습니다(158.0.8127.37은 오프셋 20360). 헤더는 LZMA로 압축돼 있습니다.
   - `Chrome-bin/<버전>/chrome.dll`은 **압축 없이(Copy)** 저장돼 있습니다. 파일 264개 폴더 중 262개가 Copy이고, 나머지 2개는 BCJ2라 표준 라이브러리로 풀 수 없지만 `chrome.dll`과는 무관합니다.
   - 표준 라이브러리만으로 꺼낸 `chrome.dll`이 설치된 파일과 바이트 단위로 같았습니다.
   - `build_cache.py` 전체 실행(설치 파일 다운로드, 추출, 이 PC의 PDB로 심볼 찾기)은 1분 30초, 최대 메모리 2.2 GB였고, 생성된 파일의 주소 17개가 Windhawk가 찾은 값과 같았습니다.
   - PDB 다운로드는 `Accept-Encoding: gzip`이면 gzip으로 옵니다. `Content-Length`는 오지 않습니다.
   - 첫 CI 실행(2026-12-01)은 158.0.8127.37·.89와 159.0.8154.33의 파일을 만들었고, `build` job이 PDB 3개를 받고도 1분 19초에 끝났습니다. `raw.githubusercontent.com`에서 받은 .37 파일은 Windhawk 값과 같았고, 없는 파일은 404였습니다.
2. ~~표준 라이브러리만 쓰는 Python PDB(MSF) 리더가 5.8 GB PDB에서 걸리는 시간과 메모리.~~ 확인함(2026-12-01, `tools/symbol-cache/pdb_publics.py`).
   - Chrome 158.0.8127.37 PDB에서 6.6초, 최대 메모리 2.1 GB(심볼 레코드 스트림을 한 번에 읽음).
   - 17개 주소가 Windhawk가 저장한 로컬 캐시 값(`HKLM\SOFTWARE\Windhawk\Engine\ModsWritable\<mod>\SymbolCache`)과 모두 같았습니다. 모두 `.text`에 있고 ICF 별칭은 없었습니다.
   - 이 PDB는 PDB 정보 스트림의 age가 2, DBI age가 1입니다. `chrome.dll`의 CodeView age와 심볼 서버 ID는 **DBI age**(1)와 맞으므로, ID 비교에는 DBI age를 씁니다.
3. 404 응답을 `raw.githubusercontent.com`이 얼마나 캐시하는지(배포 직후 지연에 영향).
4. ~~`extract_mod_symbols.py`가 이 모드 파일에서 17개 심볼을 그대로 뽑는지.~~ 쓰지 않기로 함("namespace" 참고).
5. ~~Actions의 `GITHUB_TOKEN`으로 다른 저장소(`imputnet/helium-windows`)의 공개 아티팩트를 받을 수 있는지.~~ 받을 수 있습니다. 2026-12-05 실행(run 47535467531)에서 Helium 0.22.7.1·0.22.6.1 파일을 만들었고, 빌드마다 약 3분 걸렸습니다.

## 구현 순서

각 단계는 따로 커밋합니다.

1. (완료) `tools/symbol-cache/pdb_publics.py`: PDB 리더 + 이 PC의 PDB로 결과 검증
2. (완료) `tools/symbol-cache/build_cache.py`: 버전 조회, Omaha, 추출, 검증, 파일 쓰기(로컬에서 한 버전으로 시험)
3. (완료) `.github/workflows/symbol-cache.yml` + `symbol-cache` 브랜치 생성, 현재 Stable·Beta 파일 생성
4. (완료) 모드: `onlineCacheUrl`, Google 다운로드 제거, 설정(`symbolCache`), 주소 검증, README·안내문·설정 설명
   - 상류 검사 오류 0개(검증용 사본의 버전만 1.1.0으로 바꿔서), 검토 항목은 `onlineCacheUrl`과 `noUndecoratedSymbols`. Windhawk clang 컴파일은 경고 없음.
   - 3단계의 워크플로가 돌고 현재 Stable·Beta 파일이 올라간 뒤에만 배포합니다. 그 전에 배포하면 PDB가 없는 사용자는 모드를 전혀 쓸 수 없습니다.
5. (완료) `AGENTS.md`의 저장소 구성, "심볼 캐시", 검증, 릴리즈 절차 갱신
6. (완료) 실제 Chrome 확인: Windhawk의 로컬 캐시 값과 PDB 폴더를 치운 상태에서 캐시만으로 효과가 적용되는지 확인
   - 2026-12-01, Chrome 158.0.8127.37: `chrome.dll.pdb` 폴더가 없는 상태에서 효과가 적용됐습니다. 새로 저장된 로컬 캐시 값은 심볼이 캐시 파일 순서로 적혀 있어, 온라인 캐시에서 받은 것입니다(PDB에서 찾으면 PDB 순서).
