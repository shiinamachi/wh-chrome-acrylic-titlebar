# AGENTS.md

이 문서는 이 저장소에서 작업하는 AI 에이전트(및 사람 기여자)가 따라야 할 규칙을 정의합니다.

## 프로젝트

- 이름: `wh-chrome-acrylic-titlebar`
- 내용: Google Chrome의 탭 줄과 주소창 줄 뒤에 Windows 11 Acrylic 배경이 보이게 하는 Windhawk 모드 (`chrome-acrylic-titlebar`). 같은 `chrome.exe`·`chrome.dll` 이름을 쓰는 [Helium](https://github.com/imputnet/helium-windows)도 지원합니다.
- 라이선스: MIT (`LICENSE` 참고)

## 저장소 구성

- `chrome-acrylic-titlebar.wh.cpp`: 모드 원본. Windhawk 메타데이터, 안내문(`WindhawkModReadme`), 설정(`WindhawkModSettings`), 코드가 한 파일에 들어 있습니다.
- `README.md`: 모드 안내문과 같은 내용입니다.
- `tools/symbol-cache/`, `.github/workflows/symbol-cache*.yml`: 심볼 캐시를 만드는 도구와 워크플로(아래 "심볼 캐시"). 테스트는 `python -m unittest discover -s tools/symbol-cache`입니다.
- `symbol-cache` 브랜치: 워크플로가 만드는 캐시 파일. 손으로 고치지 않습니다.
- `docs/symbol-cache-design.md`: 심볼 캐시 설계와 확인한 사실.
- 이 저장소에 개발 이력을 모두 남기고, 배포는 `shiinamachi/windhawk-mods`에서 합니다(아래 "배포").

## 커밋 규칙

### 커밋 단위

- **작고 복구 가능한 범위의 작업이 하나 완료될 때마다 즉시 커밋합니다.**
  - 여러 관심사를 하나의 커밋에 섞지 않습니다.
  - 각 커밋은 그 자체로 의미가 있고, 단독으로 되돌릴(revert) 수 있어야 합니다.
  - 빌드/동작이 깨진 상태로 커밋하지 않습니다.
- 작업을 모두 끝낸 뒤 한꺼번에 커밋하지 않습니다.

### 커밋 메시지

커밋 메시지는 [Conventional Commits 1.0.0](https://www.conventionalcommits.org/en/v1.0.0/)을 준수합니다.

```
<type>[optional scope]: <description>

[optional body]

[optional footer(s)]
```

- `type`
  - `feat`: 새로운 기능
  - `fix`: 버그 수정
  - `docs`: 문서 변경
  - `style`: 동작에 영향 없는 포맷팅 등
  - `refactor`: 기능 변경 없는 코드 구조 개선
  - `perf`: 성능 개선
  - `test`: 테스트 추가/수정
  - `build`: 빌드 시스템, 의존성 변경
  - `ci`: CI 설정 변경
  - `chore`: 그 외 잡무 (설정 파일 등)
  - `revert`: 이전 커밋 되돌리기
- `description`은 명령형 현재 시제로 간결하게 작성하고, 끝에 마침표를 붙이지 않습니다.
- 하위 호환성을 깨는 변경은 `type!:` 형식을 사용하거나 footer에 `BREAKING CHANGE:`를 명시합니다.

예시:

```
feat(theme): add dark accent color palette
fix: correct window border color on high-DPI displays
docs: update installation guide
```

이 저장소의 초기 이력에는 `shiinamachi/windhawk-mods` 브랜치에서 옮겨 온 `Chrome Acrylic Titlebar: ...` 형식의 커밋이 섞여 있습니다. 새 커밋은 위 규칙을 따릅니다.

## README와 모드 안내문

- `README.md`와 `chrome-acrylic-titlebar.wh.cpp`의 `// ==WindhawkModReadme==` 블록(`/*` 다음 줄부터 `*/` 앞까지)은 **글자 하나까지 같아야 합니다.**
- 안내문을 고칠 때는 `README.md`를 고친 뒤 그 내용을 그대로 cpp 블록에 복사하고, 같은 커밋에 넣습니다.
- 확인:

  ```bash
  python3 -c "s=open('chrome-acrylic-titlebar.wh.cpp',encoding='utf-8').read();a=s.index('// ==WindhawkModReadme==\n/*\n')+28;b=s.index('*/\n// ==/WindhawkModReadme==');print('same' if s[a:b]==open('README.md',encoding='utf-8').read() else 'DIFFERENT')"
  ```

- 안내문, 설정 이름과 설명, 코드 주석은 영어로 씁니다. 상류(`ramensoftware/windhawk-mods`) 카탈로그의 관례입니다.
- README와 설정 설명은 **사용자용 문서**입니다. 이 모드가 무엇인지, 처음 실행할 때 무엇이 일어나는지, 각 설정이 화면에서 무엇을 바꾸는지를 씁니다. 후킹하는 함수, 색 ID, 심볼 이름 같은 구현 설명은 넣지 않고 아래 "구현 개요"에 둡니다.
- 설정을 추가하거나 동작을 바꾸면 README의 "Settings"와 설정 `$description`을 함께 고칩니다.

### 이미지

- README 이미지는 이 저장소의 `images/`에 두고, Markdown 이미지 문법으로 `https://raw.githubusercontent.com/shiinamachi/wh-chrome-acrylic-titlebar/refs/heads/main/images/<파일>` 주소를 씁니다. 상류는 `i.imgur.com`과 `raw.githubusercontent.com`의 공개 주소만 받고, 상대 경로나 `<img>` 태그는 오류입니다. 그래서 이 저장소는 공개로 둡니다.
- 상류는 이미지를 처음 본 때의 내용으로 보관하고 갱신하지 않습니다. 이미지를 바꿀 때는 기존 파일을 덮어쓰지 말고 **새 파일 이름**으로 추가한 뒤 README 주소를 바꿉니다.
- 이미지 하나는 2 MB 미만으로 유지합니다.
- 스크린샷에 개인 정보(프로필 사진, 작업 표시줄 앱, 열린 탭 제목 등)가 보이면 넣기 전에 사용자에게 확인합니다.

## 버전

- `@version`은 배포할 때만 올립니다. 개발 중 커밋마다 올리지 않습니다.
- 한 번 배포한 버전 번호는 다시 쓰지 않습니다. 상류는 업데이트마다 더 높은 버전을 요구합니다.
- 예외: 상류 PR이 **머지되기 전에** 리뷰에 맞춰 그 PR을 고칠 때는 같은 버전으로 fork에 배포 커밋을 하나 더 올립니다. 상류는 머지된 버전만 기록하므로, 머지 전 수정은 같은 버전의 일부입니다. 이때 이 저장소의 `v<버전>` 태그는 새 기준 커밋으로 옮깁니다.

## 배포 (`shiinamachi/windhawk-mods`)

- `shiinamachi/windhawk-mods`는 `ramensoftware/windhawk-mods`의 fork이며, **배포할 버전마다 커밋 하나만** 올립니다. 개발 이력은 이 저장소에만 남깁니다.
- 배포 커밋은 fork의 브랜치에 `mods/chrome-acrylic-titlebar.wh.cpp` 파일 하나만 바꾸고, 메시지는 상류 관례대로 `Chrome Acrylic Titlebar v<버전>`으로 씁니다.
- **브랜치에 push까지만 합니다.** `ramensoftware/windhawk-mods`에 PR을 여는 것, 상류 저장소에 댓글이나 이슈를 남기는 것은 사용자가 명시적으로 요청할 때만 합니다. "제출"처럼 모호한 표현은 push까지로 해석하고 묻습니다. 공개 PR은 삭제할 수 없고 닫기만 할 수 있습니다.
- 상류 PR 규칙: 파일 하나(`mods/<mod-id>.wh.cpp`)만 담고, `@github`가 PR 작성자 프로필과 같아야 하며, PR 본문에 템플릿의 "Mod authorship" 섹션을 남겨야 합니다.
- 작성자 메타데이터:
  - `@author`는 표시 이름이라 `shiinamachi`를 씁니다.
  - `@github`는 PR을 여는 사용자 계정인 `https://github.com/kentakang`으로 둡니다. `shiinamachi`는 조직 계정이라 PR 작성자가 될 수 없어서, `@github`를 조직으로 바꾸면 상류 검사가 항상 실패합니다.
  - 상류에 한 번 등록되면 두 값 모두 바꿀 수 없으니 임의로 바꾸지 않습니다.
  - `@homepage`는 `https://github.com/shiinamachi`(조직 프로필)입니다.

### 릴리즈 요청을 받았을 때

사용자가 "릴리즈해 줘"처럼 배포를 지시하면, **그 요청을 받은 시점의 이 저장소 최신 코드**를 `shiinamachi/windhawk-mods`에 배포 커밋 하나로 올립니다. 배포는 이 저장소가 원본이고, fork에서 코드를 직접 고치지 않습니다.

1. **기준 커밋 정하기**
   - 원격 저장소를 fetch해서, 요청 시점의 `origin/main` 최신 커밋을 배포 기준으로 삼습니다.
   - 커밋하지 않은 변경이나 아직 push하지 않은 로컬 커밋이 있으면, 배포에 포함할지 사용자에게 묻습니다. 포함한다면 먼저 커밋·push해서 기준 커밋이 원격에 있게 합니다.
   - 기준 커밋의 SHA를 기록해 두고, 이후 단계는 모두 그 커밋의 파일로 진행합니다.

2. **버전 정하기**
   - fork의 배포 브랜치에 마지막으로 올린 버전(없으면 상류 카탈로그에 있는 버전)을 확인합니다.
   - 기준 커밋의 `@version`이 그보다 높지 않으면 새 버전이 필요합니다. 단, 그 버전의 상류 PR이 아직 머지 전이고 리뷰 대응이라면 같은 버전을 씁니다("버전"의 예외). 변경 내용에 맞는 버전(기능 추가는 minor, 수정만 있으면 patch)을 제안하고 사용자 확인을 받은 뒤, 이 저장소에 버전을 올리는 커밋(`chore(release): bump version to <버전>`)을 만들어 push합니다. 이 커밋이 새 기준 커밋이 됩니다.
   - 배포 커밋에 넣을 변경 목록을 직전 배포 이후의 이 저장소 커밋들로 정리합니다.

3. **검증하기**
   - 기준 커밋의 파일로 "검증"의 세 가지를 모두 통과해야 합니다. 상류 검사 스크립트는 요청 시점의 상류 `main`에서 새로 받아 씁니다. 실제 Chrome 확인을 아직 하지 않은 변경이 있으면 사용자에게 알리고 진행 여부를 묻습니다.
   - README와 안내문이 같은지도 확인합니다.
   - 기준 커밋의 `kSymbolCacheUrl` namespace에 현재 Stable·Beta 빌드와 Helium 최신 릴리스의 캐시 파일이 `symbol-cache` 브랜치에 있는지, 최근 `Symbol cache` 워크플로가 성공했는지 확인합니다("심볼 캐시").

4. **fork에 배포 커밋 올리기**
   - fork의 `main`이 상류보다 뒤처져 있으면 먼저 동기화합니다. 상류에 워크플로 파일 변경이 있으면 `gh` 토큰에 `workflow` 권한이 필요하니, 사용자에게 GitHub의 "Sync fork" 버튼이나 `gh auth refresh -s workflow`를 요청합니다.
   - 배포 브랜치는 버전마다 최신 fork `main`에서 `chrome-acrylic-titlebar-v<버전>`으로 새로 만듭니다. 상류는 PR을 squash로 머지해서, 이전 배포 브랜치는 상류와 갈라지고 강제 push 없이는 다시 쓸 수 없습니다. 머지 전 리뷰 대응("버전"의 예외)은 그 버전의 브랜치에 커밋을 더합니다. 1.0.0은 `chrome-acrylic-titlebar` 브랜치로 배포했습니다.
   - 그 브랜치에 `mods/chrome-acrylic-titlebar.wh.cpp`를 기준 커밋의 파일과 바이트 단위로 같게 넣고, 이 파일 하나만 바뀐 커밋 하나를 만듭니다.
     - 제목: `Chrome Acrylic Titlebar v<버전>`
     - 본문: 2단계에서 정리한 변경 목록. 상류는 이 내용을 모드 변경 이력으로 보여 줍니다.
     - footer: `Source: shiinamachi/wh-chrome-acrylic-titlebar@<기준 커밋 SHA>`
   - push까지만 합니다. PR은 열지 않습니다.

5. **기록하기**
   - push한 뒤 fork 브랜치의 파일이 기준 커밋의 파일과 같은지 다시 확인합니다.
   - 이 저장소의 기준 커밋에 `v<버전>` 태그를 달아 push합니다. 어떤 소스가 어느 버전으로 배포됐는지 태그로 찾을 수 있게 합니다.
   - 사용자에게 배포한 버전, 기준 커밋, fork 커밋 링크를 알리고, 상류 PR은 요청하면 열 수 있다고 덧붙입니다.

## 검증

배포 전이나 코드를 바꾼 뒤에는 둘 다 통과해야 합니다.

1. **상류 검사 스크립트:** `ramensoftware/windhawk-mods`의 `.github/pr_validation.py`, `preprocessor.py`, `extract_mod_symbols.py`를 받아 같은 폴더(`.github/`)에 두고, 모드 파일을 `mods/chrome-acrylic-titlebar.wh.cpp` 위치에 둔 뒤 실행합니다(`requests`, `pyyaml` 필요).

   ```bash
   python .github/pr_validation.py mods/chrome-acrylic-titlebar.wh.cpp kentakang 11825619
   ```

   오류와 검토 항목 모두 0개여야 합니다. `@version`을 올리기 전의 개발 중 파일은 "이미 쓴 버전" 오류가 하나 나므로, 복사본의 버전만 바꿔 확인합니다.
   - `noUndecoratedSymbols`(로컬에 Chrome PDB가 있을 때 약 5.8 GB의 전체 심볼을 언데코레이트하면 매우 느림)와 `onlineCacheUrl`(작성자가 운영하는 심볼 캐시, "심볼 캐시")은 상류가 이 모드에 허용했습니다(`MOD_NO_UNDECORATED_SYMBOLS_TARGETS`, `MOD_ONLINE_CACHE_URL_TARGETS`에 `'chrome-acrylic-titlebar': {'chrome.dll'}`). `chrome.dll`이 아닌 모듈을 후킹하면 검토 항목이 다시 생깁니다.

2. **컴파일:** Windhawk 앱이 쓰는 것과 같은 옵션으로, Windhawk에 들어 있는 clang으로 빌드합니다. 경고 없이 끝나야 합니다.

   ```
   clang++.exe -std=c++23 -O2 -shared -DUNICODE -D_UNICODE -DWINVER=0x0A00 -D_WIN32_WINNT=0x0A00 -D_WIN32_IE=0x0A00 -DNTDDI_VERSION=0x0A000008 -D__USE_MINGW_ANSI_STDIO=0 -DWH_MOD "-DWH_MOD_ID=L\"chrome-acrylic-titlebar\"" "-DWH_MOD_VERSION=L\"<버전>\"" "<Windhawk>\Engine\<엔진 버전>\64\windhawk.lib" -x c++ chrome-acrylic-titlebar.wh.cpp -include windhawk_api.h -target x86_64-w64-mingw32 -Wl,--export-all-symbols -o mod.dll -ldwmapi -lshell32 -lole32 -Wall -Wextra
   ```

   작업 폴더는 `<Windhawk>\Compiler`입니다.

3. **실제 Chrome 확인:** 사용자가 Windhawk에서 모드를 갱신하고 Chrome을 완전히 재시작한 뒤 캡처로 확인합니다. 비활성 창은 Acrylic이 단색으로 바뀌므로, 활성 창 캡처로 판단합니다.

## 구현 개요

Chrome은 창에 Mica 배경을 지정하지만 탭 줄과 주소창 줄을 불투명하게 칠해서 가립니다. 이 모드는 `chrome.dll`의 다음 함수들을 후킹해 그 칠하기를 걷어 내거나 바꿉니다. 모든 이름은 Chrome 158.0.8127.37 PDB로, 세로 탭용 여섯 개(`CustomCorners::PaintPath`, `CustomFloatingCorner::OnPaint`, `views::View::GetLocalBounds`, `views::View::GetPreferredSize`, `CustomCornersBackground::Paint`, `CustomCornersBackground::SetUseBackgroundBlur`)는 158.0.8127.108 PDB로 확인했습니다.

| 대상 | 후킹 | 하는 일 |
| --- | --- | --- |
| 창 투명도 | `BrowserDesktopWindowTreeHostWin::ShouldWindowContentsBeTransparent` | `true`를 돌려줘 브라우저 창을 투명 배경으로 출력하게 합니다. |
| 배경 효과 | `DwmSetWindowAttribute`(`DWMWA_SYSTEMBACKDROP_TYPE`) | 표시한 창의 Mica 요청을 설정한 효과(기본 Acrylic)로 바꿉니다. |
| 제목 표시줄 | `BrowserFrameViewWin::OnPaint` | 칠하지 않습니다. 처음 그릴 때 그 창의 HWND(`views::HWNDForView`)를 브라우저 창으로 표시하고 배경 효과를 바꿉니다. 이 함수는 브라우저 창 프레임만 거치므로 다른 Chrome 창은 표시되지 않습니다. 시크릿 창이면 어두운 틴트를 칠하고 HWND에 시크릿 표시를 남깁니다(`BrowserFrameView::GetBrowserView` → `BrowserView::GetProfile` → `Profile::IsIncognitoProfile`, `views::HWNDForView`). |
| 비활성 탭 | `HorizontalTabStyleViews::PaintTab` 동안 `ui::ColorProvider::GetColor`, `TabStyleViewDelegateImpl::ShouldPaintTabBackgroundColor` | 탭을 그리는 동안에만 비활성 탭 색(`kColorTabBackgroundInactiveFrame*`)을 투명하게, 선택한 탭 색(`kColorTabBackgroundSelected*Frame*`)을 알파 0.8로 바꿉니다. 비활성 탭은 채우기를 하되 보이지 않고, hover 색은 그 위에 섞여 그대로 보입니다. Helium은 hover를 따로 그리지 않고 이 채우기 색으로만 그려서(`ui/tabs.patch`), 채우기 자체를 건너뛰면 hover도 사라집니다. 그래서 `TabStrip::SetIsGlassFrame`으로 채우기를 끄던 방식은 쓰지 않습니다. 새 `TabView` 경로의 `TabStyleViewDelegateImpl::ShouldPaintTabBackgroundColor`는 탭을 그리는 동안엔 원래 값을, 그 밖에선 `false`를 돌려줍니다. |
| 가로 탭 줄(Helium) | `views::View::OnPaintBackground` | 클래스 이름이 `HorizontalTabStripRegionViewNew`, `HorizontalTabStripRegionViewOld`면 배경을 건너뜁니다. Helium은 이 뷰에 프레임 색 `ThemedBackground`를 더합니다(`ui/frame-background.patch`). Chrome의 이 뷰에는 배경이 없어 영향이 없습니다. |
| 설치된 웹 앱 | `BrowserFrameViewWin::OnPaint`, `SHGetPropertyStoreForWindow` | 웹 앱 설정(`webApps`, 기본 꺼짐)이 꺼져 있으면, 처음 그릴 때 창의 AppUserModelID에 `._crx_`가 있는 창(설치된 웹 앱. Chrome이 `WM_CREATE`에서 `<브라우저>._crx_<앱 ID>[.<프로필>]`로 지정하고, 긴 부분은 앞부분을 남기고 줄입니다)에 제외 표시를 남기고 원래대로 칠합니다. 제외한 창은 브라우저 창으로 표시하지 않으므로 배경 효과·창 단추가 바뀌지 않고, `OnPaintBackground`와 `CustomFloatingCorner::OnPaint` 처리도 건너뜁니다. 웹 앱은 제목 글자와 창 단추 색을 앱 테마 색에 맞춰 고르는데(`kColorFrameCaption*`, `kColorCaptionForeground*`), 배경 효과의 밝고 어두움은 창의 색 모드(`DWMWA_USE_IMMERSIVE_DARK_MODE`)를 따라서 글자가 거의 보이지 않을 수 있습니다(이슈 #6). 탭 색·모양 후킹은 창을 알 수 없어 탭 줄이 있는 웹 앱에도 적용됩니다. `ShouldWindowContentsBeTransparent`도 창을 구분하지 못해 `true`를 돌려주지만, 원래 칠하기가 불투명해서 보이지 않습니다. 결정은 창마다 한 번이라, 설정 변경은 새로 연 웹 앱 창부터 적용됩니다. |
| 주소창 줄 | `views::View::OnPaintBackground` | 클래스 이름이 `ToolbarView`, `BookmarkBarView`, `TopContainerView`면 `kClear`로 지우고 시크릿 창이면 틴트를 다시 칠합니다(아래에 Chrome이 칠한 불투명한 층이 있어서, 칠하지 않기만으로는 투명해지지 않습니다). `OmniboxViewViews`, `LocationIconView`, `ToolbarDivider`는 배경을 건너뜁니다. |
| 세로 탭 줄 | `views::View::OnPaintBackground`(`VerticalTabStripRegionView`), `CustomFloatingCorner::OnPaint` 동안 `CustomCorners::PaintPath`, `CustomCornersBackground::Paint` | 세로 탭 줄은 자기 레이어에 `CustomCornersBackground`로 프레임 색을 칠하고, 탭 줄과 주소창 줄·페이지 사이의 둥근 모서리 조각(`CustomFloatingCorner`)도 프레임 색이나 툴바 색으로 칠합니다. 이들을 칠하는 동안에만 `PaintPath`의 채우기 중 `FrameTheme`(variant 0)과, 투명 툴바 설정이면 `ToolbarTheme`(variant 1)을 건너뜁니다. 테두리 선은 `DrawPath`로 따로 그려서 남습니다. `ColorChoiceWithAlpha`는 12바이트라 포인터로 넘어오고, variant 번호는 +4 바이트입니다. 후킹 전에 `PaintPath` 앞부분에 `cmp byte ptr [r9+4], 1`이 있는지 확인합니다. 접힌 세로 탭이 마우스를 올려 페이지 위로 펼쳐질 때(또는 탭 정리 패널을 보일 때)는 실제 너비(`GetLocalBounds`)가 선호 너비(`GetPreferredSize`)보다 커집니다. 그때는 뒤가 페이지라 Acrylic이 보이지 않으므로, `FrameTheme` 채우기의 불투명도(+8 바이트, `movss xmm0, [r9+8]`도 함께 확인)를 0.8로 낮추고, 그 배경(`CustomCornersBackground::Paint`의 `this`)에 `SetUseBackgroundBlur(true)`를 불러 뒤의 페이지를 흐립니다. Chrome은 이것을 glass 모드에서만 부릅니다. 펼침이 끝나면 `false`로 되돌립니다. 이 함수는 상태가 같으면 바로 돌아옵니다. Helium에는 `SetUseBackgroundBlur`가 없어 반투명만 적용됩니다. 세로 탭에서는 창 단추 뒤가 `ToolbarView` 바깥의 `TopContainerView` 영역이라, 위 주소창 줄 처리로 투명해집니다. macOS의 glass 모드는 Windows에서 쓸 수 없어 쓰지 않습니다. Helium은 `CustomFloatingCorner`를 모두 지워 그 심볼이 없으므로, 모서리 후킹은 심볼이 있을 때만 넣습니다. |
| 색 | `ui::ColorProvider::GetColor` | 주소창(`kColorLocationBarBackground*`)은 알파만 낮추고, 활성 탭(`kColorTabBackgroundActiveFrame*`)과 시크릿 칩(`kColorAvatarButtonHighlightIncognito`)은 어두운 테마에서 흰색 반투명 강조로, 탭 줄 버튼 배경(`kColorNewTabButton*Background*`, `kColorTabSearchButtonBackground`)은 투명하게 합니다. 색 ID는 `ChromeColorIdToCSSColorId`를 ID 0부터 불러 이름으로 찾습니다. 이 함수는 Chrome 색 ID면 `chrome.dll` 읽기 전용 데이터 안의 CSS 형식 이름(`--color-…`, 대문자 앞에 `-`를 넣고 소문자로 바꾼 것. `CR`은 `-c-r`)을 `std::string_view`로, 그 밖의 ID면 빈 값을 돌려주고, 할당도 검사도 하지 않습니다(Chromium 158~161 소스, 159 기계어로 확인). x64에서 16바이트 `string_view`는 호출자가 ID 앞에 넘기는 버퍼로 돌아옵니다. 돌려받은 이름이 모두 이미지 안에 있고 `--color-[a-z0-9-]…` 형식일 때만 ID를 씁니다. `ChromeColorIdName`은 쓰지 않습니다. 158까지는 모르는 ID에 `CHECK`(M162까지 치명적이지 않음)가 걸리고, 159부터는 `DCHECK`이지만 Chromium TODO(crbug.com/583315848)가 `CHECK`로 바꿀 예정이라, ID마다 부르면 언젠가 Chrome이 시작할 때마다 죽습니다. 기계어로 표를 읽던 방식은 상류 메인테이너가 어셈블리에 기대지 말라고 해서 버렸습니다. |
| 활성 탭 모양 | `HorizontalTabStyleViews::GetPath` | `PathType::kActiveTab`(0) 요청에 `kHighlight`(3)를 돌려줘, 주소창 줄과 이어지는 폴더 모양 대신 둥근 모양으로 그립니다. |
| 탭 구분선 | `HorizontalTabStyleViews::PaintTab` 동안 `gfx::Canvas::DrawRoundRect` | 탭 그리기에서 이 함수는 구분선에만 쓰이므로 건너뜁니다. 구분선 색은 Chrome이 알파를 덮어써서 색으로는 숨길 수 없습니다. |
| 창 단추 | `Get/SetWindowLong(Ptr)W` | 투명한 탭 줄 아래에 Windows가 그리는 기본 창 단추를 숨기려고 표시한 브라우저 창의 `WS_SYSMENU`를 빼고, Chromium에는 원래 스타일을 보여 줍니다(Brave Acrylic 방식). 스타일 변경은 그리기 도중에 하지 않도록 스레드 풀 작업 객체 하나로 하고, 모드를 내릴 때 그 작업이 끝나기를 기다린 뒤 원래대로 되돌립니다. |

필수 심볼은 `ShouldWindowContentsBeTransparent`, `BrowserFrameViewWin::OnPaint`, `views::HWNDForView`입니다. 하나라도 없으면 모드는 Chrome을 건드리지 않습니다. 나머지는 기능별로, 필요한 심볼이 모두 있을 때만 켭니다.

심볼은 `chrome.dll`이 로드될 때 작업 스레드에서 찾고 최대 4초 기다립니다. 그보다 오래 걸리면 Chrome은 효과 없이 시작하고, 찾은 주소는 Windhawk가 캐시해 다음 실행부터 적용됩니다.

## 심볼 캐시

모드는 기본 설정에서 Chrome PDB를 받지 않습니다. Windhawk가 로컬 캐시 다음으로 `onlineCacheUrl`(`kSymbolCacheUrl`)의 `<namespace>/pdb_<PDB ID>.txt`를 받아 주소를 얻습니다. `symbolServer`는 빈 문자열이라 Symbols 폴더에 이미 있는 PDB만 씁니다. 사용자가 폴백 설정(`googleSymbolsFallback`, 기본 꺼짐)을 켜면 `symbolServer`가 Chromium 심볼 서버가 되어, 캐시에 없는 빌드의 PDB를 받습니다(상류 메인테이너 요청). 받은 주소는 모두 `chrome.dll`의 실행 가능한 섹션 안에 있어야 하고, 하나라도 아니면 Chrome을 건드리지 않습니다. 설계와 확인한 사실은 `docs/symbol-cache-design.md`에 있습니다.

- **생성:** `.github/workflows/symbol-cache.yml`이 30분마다 versionhistory에서 Stable·Beta의 배포 중이거나 7일 안에 배포가 끝난 빌드를 찾아, Omaha 설치 파일의 `chrome.dll`과 Chromium 심볼 서버의 PDB로 캐시 파일을 만들고 `symbol-cache` 브랜치에 커밋합니다. Omaha가 주지 않는 단계 배포 빌드는 심볼 서버의 `chrome.dll`을 씁니다. 키(PE timestamp)는 버전 태그의 커밋 시각에 패치 번호(초)를 더해 계산합니다. 도구는 `tools/symbol-cache/`에 있고 표준 라이브러리만 씁니다.
- **Helium:** 같은 워크플로가 `helium` 채널로, 7일 안에 게시된 `imputnet/helium-windows` 릴리스마다 릴리스 zip의 `chrome.dll`과 릴리스 노트가 가리키는 Actions run의 심볼 아티팩트(보관 4일)의 `chrome.dll.pdb`를 Range 요청으로 꺼내 같은 namespace에 캐시 파일을 만듭니다(`tools/symbol-cache/helium.py`). 아티팩트를 받으려면 `GITHUB_TOKEN`이 필요합니다. `config.json`에서 `"helium": true`인 namespace(`s4`부터)만 만듭니다. Helium의 `chrome.dll` 파일 버전은 Chromium 버전이 아니라 Helium 버전입니다. 새 namespace를 만들 때 Helium 지원을 이어 가려면 `"helium": true`를 함께 적습니다.
- **올리지 않는 경우:** 한 심볼이 여러 주소에 있거나, 실행 코드 밖에 있거나, 다른 공개 심볼과 주소를 공유(ICF)하면 그 빌드의 파일을 만들지 않고 워크플로를 실패시킵니다. 단, namespace의 `callOnly`에 적은 심볼(모드가 후킹하지 않고 호출하거나 코드를 읽기만 하는 심볼)은 ICF여도 파일을 만듭니다. 합쳐진 함수는 기계어가 같아서 호출 결과도 같기 때문입니다. 필수 심볼이 없으면 파일은 만들고 실패로 표시합니다. 실패 알림이 오면 그 Chrome 빌드에 맞춰 모드를 고칠지 판단합니다.
- **지원하지 못하는 빌드:** Extended Stable, Dev, Canary. 단계 배포 빌드는 심볼 서버에 x64 `chrome.dll`이 올라오기 전까지 건너뛰고 로그에만 남깁니다. Helium은 심볼 아티팩트가 만료된 릴리스를 건너뜁니다. Google 폴백은 Helium에 쓸 수 없습니다.
- **namespace:** 캐시 파일은 모드가 요청하는 심볼 목록과 정확히 맞아야 합니다. 그래서 `chromeDllHooks`의 심볼을 추가·삭제·변경하면 다음을 같은 커밋에서 합니다.
  1. `tools/symbol-cache/config.json`의 `namespaces` 끝에 새 namespace(`s2`…)를 넣고, 새 심볼 목록 해시와 필수 심볼, 호출만 하는 심볼(`callOnly`)을 적습니다.
  2. 직전 namespace에는 그 목록을 쓰는 마지막 배포 태그를 `modRef`로 적어, 아직 업데이트하지 않은 사용자의 파일도 계속 만들어지게 합니다. 오래된 namespace는 지원을 끝낼 때 지웁니다.
  3. 모드의 `kSymbolCacheUrl` 끝을 새 namespace로 바꿉니다.

  단위 테스트가 모드의 URL과 심볼 목록이 마지막 namespace와 맞는지 확인합니다. 해시는 `tools/symbol-cache/build_cache.py`의 `symbols_sha256`으로 계산합니다.
- **배포 전 확인:** 새 namespace를 쓰는 모드는 워크플로가 그 namespace의 현재 Stable·Beta 파일을 올린 뒤에만 배포합니다. 그 전에 배포하면 사용자에게 효과가 나타나지 않습니다.

## Chrome 후킹 원칙

이 모드는 `chrome.dll` 내부 함수를 PDB 심볼로 찾아 후킹합니다. 새 후킹을 넣거나 Chrome 새 버전에 맞출 때 다음을 지킵니다.

- **이름 확인:** 데코레이트된 이름이 설치된 `chrome.dll`의 PDB 공개 심볼에 정확히 있는지 확인합니다. PDB는 Google 심볼 서버(`chromium-browser-symsrv.commondatastorage.googleapis.com`)에서 받을 수 있고, `tools/symbol-cache/pdb_publics.py`로 주소·섹션·같은 주소의 다른 심볼을 볼 수 있습니다.
- **ICF 확인:** 같은 주소를 공유하는 다른 심볼이 없는지 확인합니다. 본문이 합쳐진 함수를 후킹하면 무관한 코드까지 바뀝니다. 심볼 캐시 워크플로가 새 빌드마다 이것을 다시 확인합니다.
- **실제로 불리는지 확인:** 작은 함수는 호출 측에 인라인되거나 가상 호출이 없어져서 후킹해도 효과가 없을 수 있습니다. 호출 지점을 디스어셈블해서 실제 `call`(또는 CFG 간접 호출)로 남아 있는지 봅니다.
- **안정적인 이름:** 익명 네임스페이스(`?A0x...`)나 빌드 해시 접미사(`.llvm.…`, `.e7aaf…`)가 붙은 심볼은 Chrome 업데이트마다 바뀌므로 쓰지 않습니다.
- **ABI 확인:** 값으로 객체를 돌려주는 멤버 함수는 숨은 반환 포인터가 `this` 다음 인자로 들어갑니다. 호출 지점의 레지스터 배치를 보고 후킹 함수 형태를 맞춥니다.
- **인자 구조체 확인:** 모드가 직접 만들어 넘기거나 읽는 Chrome 구조체(`NativeSizeBounds`, `NativeColorChoice` 등)는 형식이 바뀌어도 데코레이트된 이름이 그대로입니다. `NativeColorChoice`는 후킹 전에 `PaintPath`의 기계어로 확인하지만, `NativeSizeBounds`처럼 실행 중에 확인할 수 없는 것은 심볼 목록을 바꾸거나 새 Chrome 메이저 버전을 확인할 때 소스(`views::SizeBounds`는 `ui/views/layout/layout_types.h`)와 다시 맞춰 보고, 확인한 버전을 그 구조체 주석에 적습니다.
- **색 ID:** 번호는 Chrome 버전마다 바뀌므로 상수로 쓰지 않고, `ChromeColorIdToCSSColorId`로 이름에서 찾습니다. 검증에 실패하면 해당 기능만 끕니다. Chrome 내부 표를 기계어로 찾아 읽지 않습니다. 표 형식은 심볼 이름이 그대로여도 바뀝니다(159에서 바뀌어 탭·주소창 색 처리가 모두 꺼졌습니다). 새 Chrome 메이저 버전을 확인할 때는 그 버전 소스에서 이 함수가 모르는 ID에 여전히 빈 값만 돌려주는지(`CHECK`·`NOTREACHED`·덤프가 없는지) 보고, Windhawk 로그에 `Color names not recognized`, `Color names not found`가 없는지 봅니다.
- **안전한 실패:** 심볼을 못 찾거나 검증에 실패하면 그 기능만 꺼지고 Chrome은 원래대로 동작해야 합니다.
- 확인한 Chrome 버전을 안내문의 "Notes"에 적습니다.
