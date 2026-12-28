# Windows Tern + WSL 운영 가이드

## 설치 전 확인

1. 승인된 경로로 이 브랜치의 소스를 WSL에 가져옵니다. 프로젝트는 신뢰하는 로컬 파일 시스템에 둡니다.
2. Windows Tern의 기본 셸을 WSL로 설정합니다. 기본 배포판과 사용자, 설치 셸의 배포판과 사용자가 같아야 합니다. `C:\Windows\System32\wsl.exe`와 기본 드라이브 마운트 경로 `/mnt/c`를 가정합니다. Tern 원격 host 등록은 필요 없습니다.
3. WSL에서 `command -v tern`과 `tern plugin dir`을 실행합니다. Bash 스크립트에서도 호출 가능한 래퍼가 필요하며 두 번째 출력은 Windows 드라이브 경로여야 합니다. `appendWindowsPath=false`를 유지해도 됩니다. Python 3, Bash, wslpath, Windows 실행 파일 연동이 필요합니다.
4. Rust stable, Cargo, C 컴파일러와 Cargo.lock에 맞는 의존성을 승인된 캐시로 준비합니다. `--frozen`은 캐시가 없으면 중단합니다. 자동 다운로드하지 않습니다.

## 설치와 복구

기본 설치는 저장소 루트에서 진행합니다.

```bash
cargo test --frozen --manifest-path indexer/Cargo.toml
bash scripts/install-wsl.sh
bash scripts/install-wsl.sh --check
```

의존성 캐시가 없는 사내 PC에는 미리 빌드한 바이너리를 권장합니다. 승인된 빌드 환경에서 같은 커밋과 동일한 WSL 아키텍처를 사용하세요. 아래 명령은 빌드 환경의 Cargo 캐시 또는 사내 미러 설정을 사용합니다. 기본 Cargo 설정으로 실행하면 외부 레지스트리에 연결할 수 있으므로 망 분리 PC에서는 실행하지 마세요.

```bash
cargo test --locked --manifest-path indexer/Cargo.toml
cargo build --release --locked --manifest-path indexer/Cargo.toml
sha256sum indexer/target/release/tern-projects
```

배포 PC에서 승인받은 바이너리의 해시를 대조한 뒤 빌드 단계 없이 설치할 수 있습니다.

```bash
TERN_PROJECTS_BINARY=/path/to/tern-projects bash scripts/install-wsl.sh
bash scripts/install-wsl.sh --check
```

- 설치본은 Git 원격 정보가 없는 로컬 복사본입니다. Windows 플러그인 폴더에 Luau, 스타일, 번역과 이 PC의 배포판·HOME·Linux PATH 설정이 저장됩니다. 설치본의 설정 파일을 공개 저장소에 커밋하지 마세요.
- WSL 바이너리는 `~/.local/lib/tern-projects/tern-projects`, 인덱스와 라이브러리는 `~/.local/share/tern-projects/`에 둡니다. 이전 Windows DB는 자동 이전하지 않습니다. `library.sqlite`에 프로젝트와 핀이 저장됩니다.
- 기존 설치가 있으면 먼저 동작을 멈추고 Windows 플러그인 폴더와 데이터, WSL의 위 두 디렉터리를 백업하세요. 기존 링크 설치라면 Tern에서 링크를 해제해야 합니다. 의도적으로 교체할 때만 `bash scripts/install-wsl.sh --replace`를 사용합니다. 설치 후 Tern을 다시 여세요.
- 복구할 때는 Tern을 닫고 백업한 플러그인과 대응하는 바이너리 및 데이터를 함께 복원합니다. DB가 열려 있는 상태에서 복사하지 마세요.

## 프로젝트 레이아웃

프로젝트 루트에 `.tern/workspace.json`을 만듭니다. 포커스된 터미널에서 명령 팔레트를 사용하거나 Projects에서 프로젝트를 선택하고 폴더 버튼을 누릅니다. 기존 OVNFS Workspaces 뷰와 독립적으로 동작합니다.

```json
{
  "tabs": [
    {"name": "Dev", "split": "right", "panes": [{"command": "omp"}, {}]},
    {"name": "Review", "cwd": "."}
  ]
}
```

- 현재 폴더부터 Git 루트까지 찾습니다. 하위 폴더는 상위 노드 기준 상대 경로입니다. 실제 경로가 프로젝트 밖으로 나가면 거부합니다.
- 탭 최대 8개, 전체 노드 최대 32개, 깊이 6단계입니다. 분할은 right, left, up, down을 지원합니다. 명령을 생략하면 셸을 엽니다. 도구 명령은 인자 없는 `omp`만 허용합니다. 확인 전에는 열지 않습니다. 다시 실행하면 새 탭을 추가합니다.
- 임의 스크립트를 실행하는 워크스페이스와 완전 호환되지 않습니다. 프로세스 상태를 저장하거나 복원하지 않습니다.

## 워커와 스킬

`~/.cache/worker-ops/*.json`에서 이름·역할·결과·폴더를 표시합니다. 기록은 과거 결과일 수 있습니다. 폴더만으로 워커를 자동 연결하지 않습니다. 실제 작업 전송 및 중단은 Tern 에이전트 목록에서 다시 확인되는 로컬 pane만 대상으로 합니다. WSL 프로세스가 일반 터미널로만 보이면 제어 대상에 나타나지 않습니다. 새 [Conductor 현황판](conductor.md)은 직접 시작한 워커를 제어합니다. 기존 엔진이나 OMP에서 따로 시작한 워커는 자동으로 인수하지 않습니다.

`~/.agents/skills/<name>/SKILL.md` 경로를 선택해 요청에 넣을 수 있습니다. 도구가 경로를 읽을 수 있는지 확인하세요. 스킬 본문을 플러그인이 읽어 전송하지 않습니다. 전송 대상 에이전트와 모델은 사내 승인 구성을 사용하세요.

## 통신 범위와 업데이트

- 플러그인 자체의 GitHub 조회와 자동 업데이트, 원격 SSH·rsync 동기화와 원격 실행, 런타임 패키지 설치를 제거했습니다. WSL 인덱서는 stdin/stdout으로 통신합니다.
- Tern 본체의 업데이트·텔레메트리, 에이전트와 모델 제공자, CLI 탐지 시 실행하는 도움말, 사용자 지정 명령, 셸 초기화, Git과 선택적 OVNFS 도구는 별도 프로세스입니다. 이 포크는 이들의 네트워크 사용을 차단하지 않습니다. 완전 격리 환경에서는 운영체제의 송신 정책과 실행 로그를 함께 검증하세요.
- 기준 버전은 [v0.2.36의 원본 커밋](https://github.com/thegeneralist01/tern-projects/commit/7c832bcd14f400e8f30dcac1037063dc4e1dd179)입니다. 월 1회 변경을 검토하고 긴급 수정은 수시 확인합니다. 필요한 커밋만 별도 브랜치에 적용한 다음 통신 경로·테스트·아래 수동 점검을 다시 확인합니다. 버전 번호가 같아도 배포 커밋을 기록하세요.

## Windows에서 확인할 항목

1. `--check`에서 설치된 매니페스트와 WSL의 로컬 프로토콜 응답을 확인합니다. Windows → WSL 실행 자체는 다음 단계에서 확인합니다.
2. 공백과 한글이 있는 WSL 프로젝트를 추가하고 실제 대화 검색과 미리보기, 재시작 후 핀 보존을 확인합니다.
3. 새 채팅과 재개 후 탭의 `pwd`를 확인합니다. 예시 레이아웃에서 취소 후 탭 수가 유지되고 승인 시 탭 2개가 생기는지 확인합니다.
4. Tern이 감지한 테스트 에이전트에만 작업 전송과 중단을 시험합니다. 대상이 바뀌었을 때 재선택을 요구하는지 확인합니다.
5. 사내 네트워크 정책하에서 재시작, 새로고침, 검색, 실행 과정의 프로세스별 송신 로그를 검토하세요.
