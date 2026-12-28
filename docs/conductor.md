# Conductor 현황판

Windows Tern에서 **Projects: Agent dashboard**를 실행합니다. Projects에서 프로젝트를 선택한 뒤 하단의 활동 아이콘을 눌러도 됩니다. 새 탭 상단에서 대상 폴더를 확인하세요. 저장한 프로젝트에서 열면 해당 프로젝트로 표시 범위를 좁힙니다. [여러 레포 선택과 워커 간 대화](multi-repo.md)를 참고하세요.

## 설치 후 최초 설정

[WSL 설치 가이드](offline-wsl.md)대로 이 브랜치의 플러그인과 인덱서를 함께 설치합니다. 이전 브랜치 설치본이 있으면 작업을 종료한 뒤 백업하고 `--replace`로 다시 설치합니다. WSL의 `/usr/bin/python3` 3.12 이상, 로컬 Conductor Engine과 OMP가 필요합니다. 엔진이나 모델을 다운로드하는 기능은 없습니다.

WSL에서 이미 승인한 OMP 모델 ID를 사용합니다. 아래 명령은 모델 ID를 입력받아 별도 설정을 생성하고 엔진을 불러올 수 있는지 점검합니다. 실행 중인 OMP와 같은 계정의 로컬 설정을 사용하세요.

```bash
read -r -p '사내 OMP 모델 ID (provider/model) > ' model
python3 -I scripts/setup-conductor.py --model "$model"
```

- 기본 엔진 경로는 `~/.agents/src/conductor/`입니다. 별도 체크아웃이면 위 명령 끝에 `--engine-root /path/to/conductor-engine`을 붙입니다. `omp`가 셸 별칭이면 `--omp /absolute/path/to/omp`로 실행 파일을 지정합니다.
- 설정은 WSL의 `~/.config/tern-projects/conductor.json`과 `routing.tsv`에만 생성됩니다. 기존 파일은 덮어쓰지 않습니다. 모델·effort·역할은 이 TSV에서 직접 조정합니다. 생성된 기본 역할은 impl, fix, review-quality, review-consistency입니다. 리뷰 역할은 1~4개, 런타임은 omp, fallback은 - 로 제한합니다. 기존 엔진의 기본 라우팅은 유지합니다.
- 설정을 바꾼 뒤 `echo '{"action":"check"}' | /usr/bin/python3 -I scripts/conductor_bridge.py`로 확인합니다. 이 검사는 모델에 연결하지 않습니다. 엔진 버전 변경 시 아래 연동 테스트를 먼저 실행하세요.
- 구현과 수정은 해당 체크아웃에 승인된 `.review/00-IMPL-RULES.md`가 있어야 합니다. 자동 생성하거나 우회하지 않습니다. 리뷰만 실행할 때는 필요 없습니다.

## 사용 순서

1. 대상 프로젝트 또는 작업용 Git worktree에서 현황판을 열고 **워크플로우 시작** 또는 **기본 레포 실행**을 누릅니다. impl, fix, review 중에서 선택하고 작업 내용을 입력합니다. 확인 후 첫 단계의 각 워커가 별도 WSL 탭에서 시작합니다.
2. 구현·수정은 한 번에 한 워커만 실행합니다. 보고서와 완료 표식, 판정값을 확인한 뒤에만 **리뷰 승인**이 표시됩니다. 보고서 확인 후 승인하면 등록된 리뷰 역할들이 병렬로 실행됩니다. 각 리뷰어는 이전 단계 결과를 전달받습니다.
3. 모든 리뷰어가 PASS 또는 PASS-WITH-NITS를 반환하면 검토 완료입니다. CHANGES-REQUIRED가 있으면 **수정 승인**으로 리뷰 보고서를 fix 워커에 전달합니다. 수정 후 다시 승인해야 재검토합니다. 최대 8단계, 실행 시도 50회로 제한합니다.
4. BLOCKED, 비정상 종료, 완료 표식 누락, 잘못된 판정은 다음 단계 진행을 막습니다. **중단**은 대기 요청을 취소하거나 실행기가 직접 시작한 OMP 프로세스 그룹에 종료를 요청합니다. 진행 중인 형제 워커가 없을 때 실패한 워커만 **재시도**할 수 있습니다. 새 ID와 별도 보고서로 재시도합니다. 파일 변경은 되돌리지 않습니다.
5. **보관**은 종료된 워크플로우를 화면에서 숨기고 같은 경로에 대한 실행 잠금을 해제합니다. 자동 병합·배포·삭제는 하지 않습니다.

활성 탭은 4초마다 갱신됩니다. 위쪽 수치는 워크플로우 단위입니다. 워커가 초안을 쓰면 크기와 마지막 갱신 시간을 표시합니다. 초안은 열 때마다 다시 읽고 완료 판정에는 사용하지 않습니다. 각 행에서 워커 상태, 경과 시간, 판정, 오류와 보고서 앞 6,000자를 확인할 수 있습니다. 아래쪽은 Tern이 인식한 로컬 에이전트입니다. 같은 프로세스가 두 영역에 보일 수 있어 두 수치를 합산하지 않습니다. 외부 워커 기록은 기존 **Projects: Worker records**에서 별도로 조회합니다.

## 실행 경계

- Tern은 Windows 로컬 창에서 작업을 확인하고 WSL에서 Python 브리지를 실행합니다. 작업문은 JSON stdin으로, 워커 탭에는 생성한 ID 두 개만 전달합니다. 중복 요청·이전 리비전·검증 뒤 변경된 보고서는 거부합니다.
- 설치된 엔진의 launch_worker, 역할 선택, 가이드 적용, 쓰기 워커 충돌 검사, 보고서 판정을 사용합니다. 터미널 어댑터는 Tern 탭에서 OMP를 단발 실행합니다. 이 실행의 중단·재시도는 위쪽 워커 행에서 처리합니다. Tern이 일반 터미널로 감지해도 워커 상태는 로컬 실행기로 확인합니다.
- 구현과 리뷰용 로컬 스킬과 `agents/<역할>.md`가 있으면 워커 작업서에 참조 경로를 넣습니다. 두 기본 리뷰어는 각각 정확성·테스트와 인터페이스·일관성을 담당합니다. 원격 할당량 조회와 프로바이더 전환은 꺼 둡니다. 원격 레인, 이슈 가져오기, 워크트리 자동 생성, 커밋·PR·CI·병합, OMP 내부에서 스스로 만든 하위 작업 제어는 포함하지 않습니다.
- 리뷰 지시는 보고서 외 쓰기를 금지하지만 OS 권한을 격리하지 않습니다. 신뢰하는 전용 작업 폴더를 사용하세요. 워커가 실행하는 셸·도구와 OMP 제공자의 통신은 회사 정책으로 제한해야 합니다. 모델 ID 입력만으로 사내망 연결이 보장되지는 않습니다.
- 실행 기록·작업문·보고서는 `~/.local/share/tern-projects/conductor/<run-id>/`, 엔진 기록은 `~/.cache/worker-ops/tern-*.json`에 남습니다. 보관 후에도 로컬에 유지됩니다. 작업 탭이 유실되면 실제 프로세스 및 파일 변경을 먼저 확인하세요. 승인 대기 중인 체크아웃을 다른 도구로 수정하면 새로 검토하세요.

## 검증 재현

```bash
cargo test --manifest-path indexer/Cargo.toml --frozen
cargo build --manifest-path indexer/Cargo.toml --release --frozen
python3 scripts/test_dashboard.py
ENGINE_ROOT="$HOME/.agents" /usr/bin/python3 scripts/test_conductor.py
ENGINE_ROOT="$HOME/.agents" /usr/bin/python3 scripts/test_team.py
ENGINE_ROOT="$HOME/.agents" LUAU_TESTS=1 unshare -Urn /usr/bin/python3 scripts/test_no_network.py
```

마지막 검사는 Linux 사용자·네트워크 네임스페이스, libseccomp.so.2, Luau CLI를 사용합니다. 커널 정책상 격리가 허용되지 않으면 격리 가능한 테스트 머신에서 실행하세요. [검증 범위와 결과](validation.md)를 참고합니다.
