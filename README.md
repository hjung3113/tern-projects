# Tern Projects · Windows + WSL

[원본 Tern Projects v0.2.36](https://github.com/thegeneralist01/tern-projects/tree/7c832bcd14f400e8f30dcac1037063dc4e1dd179)을 기준으로 수정한 포크입니다. 기존 Projects 사이드바, 프로젝트 편집기, 대화 검색·미리보기, 핀, 채팅 재개와 Rust/SQLite 인덱서를 유지합니다. Windows Tern의 로컬 창에서 WSL의 프로젝트와 대화를 사용합니다.

**테스트용 브랜치입니다.** Windows Tern과 실제 WSL을 연결한 실행 검증이 남아 있습니다. 원본과 플러그인 ID가 같으므로 기존 설치가 있으면 먼저 백업하세요.

## 설치

기본 WSL 배포판의 Bash에서 이 브랜치의 저장소 루트로 이동하세요. Windows Tern의 기본 셸은 같은 배포판의 WSL로 지정합니다. WSL의 `tern` 명령은 Windows `tern.com`을 실행해야 합니다. Cargo 의존성 캐시와 Rust 빌드 환경 또는 신뢰할 수 있는 Linux용 사전 빌드가 필요합니다.

```bash
tern plugin dir
bash scripts/install-wsl.sh
bash scripts/install-wsl.sh --check
```

[설치 조건, 사전 빌드, 교체, 복구 및 검증](docs/offline-wsl.md) · [원본 사용법 참고](README.upstream.md) · [MIT](LICENSE)

## Conductor 현황판

[초기 설정·역할 지정·워크플로우](docs/conductor.md) · [빌드와 통신 검증 결과](docs/validation.md)

`Projects: Agent dashboard`에서 구현 → 사용자 승인 → 병렬 리뷰 → 필요 시 수정 및 재검토를 진행합니다. 상태, 소요 시간, 보고서, 중단·재시도·보관 기능이 있습니다. 로컬 Conductor Engine과 사내 OMP 설정을 별도 사용합니다.

[여러 레포 협업](docs/multi-repo.md)도 지원합니다. 저장한 프로젝트의 하단 활동 아이콘에서 레포 2~8개를 선택하고 **묶음 실행**을 누릅니다. 필요한 레포가 빠졌는지 확인하고 워커끼리 누락 보완 요청과 답변을 주고받을 수 있습니다.

## 추가 기능

| Tern 명령 팔레트 | 동작 |
| --- | --- |
| Projects: Open workspace layout | 프로젝트의 `.tern/workspace.json`을 확인하고 탭·분할 창을 엽니다. |
| Projects: Manage local agents | Tern이 인식한 로컬 에이전트로 이동하거나, 확인 후 작업을 보내거나 중단합니다. |
| Projects: Worker records | 로컬 워커의 기록을 보고 동일한 작업 폴더의 에이전트를 직접 선택합니다. |
| Projects: Send a local skill | 로컬 스킬 파일을 가리키는 요청을 편집하고 확인 후 전송합니다. |

플러그인의 원격 동기화, GitHub PR 조회, 업데이트 확인·설치, 로드 시 Cargo 빌드를 제거했습니다. Tern 본체와 외부 실행 파일의 통신 정책은 별도로 관리하세요. 원본 README의 온라인 설치 절차는 이 브랜치에 적용되지 않습니다.
