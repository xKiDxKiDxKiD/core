# Writer Quick

A lightweight Korean-language text editor that opens a copy of your draft
in LibreOffice Writer on demand. This optional companion runs from the
source tree and does not change the default Writer executable or file associations.

## Run

Use Python 3.12. Install dependencies with `python -m pip install -r requirements.txt`. On Windows, run `pythonw desktop.py` or `python quick.py` for the Qt editor. Older shortcuts without Qt use the installed WriterQuick runtime under LocalAppData. Use `python quick.py --legacy-tk` only for the legacy Tk interface. On Linux, run `python3 quick.py` with Tk available.
Pass a text file as the first argument to open it at launch.

- Ctrl+T or Ctrl+N creates a new tab. Ctrl+Tab switches tabs, Ctrl+W closes one. Ctrl+O, Ctrl+S and Ctrl+Shift+S open, save and save as.
- Ctrl+F searches from the cursor and wraps around.
- Ctrl+Enter or **Writer로 복사** creates a new ODT (encrypted DOCX for protected notes) under
  `~/Writer Quick/` from the current text, including unsaved edits.
  The original stays open. The ODT and text file have separate edit histories.
  Use Writer for styles, images, tables, page layout and Save As DOCX.
- Opening ODT, OTT, FODT, DOC, DOCX or RTF sends it directly to Writer.
- Set `WRITER_QUICK_SOFFICE` to the absolute path of a trusted soffice
  executable to select a specific installation or a build under instdir.
  The ODT is retained if launching fails. Open that file manually after
  correcting the path. Copies accumulate until you manage them.

The text editor supports UTF-8 TXT, MD, LOG, TEXT and extensionless files.
It preserves a UTF-8 BOM and uniform CRLF, LF or CR endings. Mixed line
endings and NUL bytes are refused. Use local regular files. Atomic replacement
can change metadata and hard links. External modification checks use metadata
and do not lock out concurrent writers.

## 탭 사용법

제목 옆의 × 또는 마우스 가운데 버튼으로 탭을 닫습니다. 제목 뒤의 점은 아직
저장하지 않은 변경을 뜻합니다. ＋로 새 메모를 추가하고 탭 옆 화살표에서
전체 목록을 확인할 수 있습니다. Ctrl+Tab과 Ctrl+Shift+Tab으로 이동합니다.

보기 메뉴와 Ctrl+마우스 휠로 글자 크기를 조절하고 Ctrl+0으로 초기화합니다.
Windows 3.0은 Qt 입력기로 조합 중인 문자와 확정된 글을 구분합니다. 한글을
직접 재조합하지 않습니다. 탭 줄의 빈 곳을 끌어 이동하고 두 번 눌러 최대화합니다.
달 또는 해 아이콘과 Ctrl+Shift+D로 밝은 화면과 어두운 화면을 전환합니다.
테마 설정은 Windows 사용자별로 유지됩니다. LibreOffice는 문서 전환 때만 시작합니다.

## 비밀번호와 복구

- **비밀번호 저장** 또는 Ctrl+Shift+P로 비밀번호를 두 번 입력하고
  새 `.docx` 파일로 저장합니다. Word와 Writer에서 비밀번호로 열 수 있습니다.
  경량판에서 다시 편집하려면 저장 창에서 `.age`를 선택하세요.
  기존 `.age`는 경량판에서 열어 비밀번호 저장으로 새 DOCX를 만드세요.
  DOCX를 열면 전체판으로 연결합니다. 경량판은 기존 서식 문서를 가져오지 않습니다.
  이전에 저장한 평문 원본은 그대로 남습니다. 이전 사본도 소급 암호화되지 않습니다.
- 경량판 전용 파일은 pyrage의 age 비밀번호 형식을 사용합니다. 암호를 잊으면 복구할 수 없습니다.
  열어 둔 동안에는 재저장과 복구본 작성에 쓸 비밀번호를 메모리에 보관합니다.
  암호 문서에서 Writer로 복사하면 같은 비밀번호의 DOCX를 새로 만듭니다.
  DOCX는 python-docx와 msoffcrypto-tool로 메모리에서 만들고 복호화 대조 후 기록합니다.
  msoffcrypto-tool의 OOXML 암호화는 실험 기능입니다. 중요한 문서는 별도 백업을 유지하세요.
- Windows에서 변경한 글은 5초마다 확인하고 최근 두 복구본을 사용자 계정으로
  보호합니다. 암호 문서는 동일한 비밀번호로 별도 암호화합니다. 다음 실행 시
  복구 여부를 묻습니다. Ctrl+Shift+R로도 확인할 수 있습니다.
- 복구본은 Windows 사용자 프로필 아래 WriterQuick/Recovery에 저장됩니다.
  정상 저장 또는 명시적으로 변경 사항을 버린 뒤에는 해당 복구본을 정리합니다.
  저장 중 장애나 장치 고장, 전원 차단 직전 입력까지 보존을 보장하지 않습니다.
- rust/는 Windows용 별도 소스 초안입니다. 실행 중인 편집기와 분리되어 있습니다.

## Verify

Run `python -B -m unittest -v` in this directory. A display is required for
the Tk integration test. Test the handoff manually by editing a note without
saving, pressing Ctrl+Enter and checking both documents. Launching a process
alone does not prove the document opened.

The normal text path loads neither UNO nor the ODT exporter. To measure
startup, compare process launch to a responsive editing window and record
working set under the same machine, input and cache conditions. Test Writer
separately without an existing background instance.
