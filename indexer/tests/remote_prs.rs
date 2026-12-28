#![cfg(unix)]
use serde_json::{json, Value};
use std::io::Write;
use std::os::unix::fs::PermissionsExt;
use std::path::PathBuf;
use std::process::{Command, Output, Stdio};

const BIN: &str = env!("CARGO_BIN_EXE_tern-projects");
struct Env { temp: tempfile::TempDir, home: PathBuf, db: PathBuf, bin: PathBuf }
impl Env {
    fn new() -> Self {
        let temp = tempfile::tempdir().unwrap();
        let home = temp.path().join("local project"); let bin = temp.path().join("bin");
        std::fs::create_dir_all(&home).unwrap(); std::fs::create_dir_all(&bin).unwrap();
        let db = temp.path().join("data/index.sqlite");
        Self { temp, home, db, bin }
    }
    fn executable(&self, name: &str, body: &str) {
        let path = self.bin.join(name); std::fs::write(&path, format!("#!/bin/sh\nset -eu\n{body}\n")).unwrap();
        std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o755)).unwrap();
    }
    fn command(&self) -> Command {
        let mut cmd = Command::new(BIN);
        cmd.env("TERN_PROJECTS_HOME", &self.home).env("HOME", &self.home).env("PATH", format!("{}:/usr/bin:/bin", self.bin.display()))
            .env("FIXTURE", self.temp.path()).arg("--db").arg(&self.db);
        cmd
    }
    fn request_raw(&self, request: Value) -> Output {
        let mut child = self.command().arg("library").stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().unwrap();
        child.stdin.take().unwrap().write_all(request.to_string().as_bytes()).unwrap(); child.wait_with_output().unwrap()
    }
    fn request(&self, request: Value) -> Value {
        let out = self.request_raw(request); assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
        serde_json::from_slice(&out.stdout).unwrap()
    }
}

#[test]
fn network_operations_are_rejected_before_spawning_tools() {
    let e = Env::new();
    for name in ["gh", "ssh", "rsync", "tailscale"] {
        e.executable(name, r#"touch "$FIXTURE/ran"; exit 1"#);
    }
    for request in [
        json!({"op":"prs","roots":[],"refresh":true}),
        json!({"op":"remote-status"}),
        json!({"op":"remote-sync","host":"build"}),
        json!({"op":"remote-folders","host":"build"}),
        json!({"op":"remote-forget","host":"build"}),
        json!({"op":"remote-launch","harness":"terminal","host":"build","path":"/srv"}),
        json!({"op":"project-save","name":"remote","icon":"folder","folders":["ssh://build/srv"]}),
    ] {
        assert!(!e.request_raw(request).status.success());
    }
    assert!(!e.temp.path().join("ran").exists());
}
#[test]
fn agy_launches_with_each_extra_folder_and_can_be_the_default() {
    let e = Env::new();
    e.executable("agy", r#"
        [ "$1" = --help ] || exit 1
        echo 'Usage of agy:
  --conversation  Resume by ID
  --add-dir       Add a directory (repeatable)'
    "#);
    let primary = e.home.canonicalize().unwrap();
    let extra = primary.join("other folder");
    let third = primary.join("third");
    std::fs::create_dir_all(&extra).unwrap();
    std::fs::create_dir_all(&third).unwrap();
    let saved = e.request(json!({"op":"settings-update","default_harness":"agy"}));
    assert_eq!(saved["settings"]["default_harness"], "agy");
    let project = e.request(json!({"op":"project-save","name":"Example","icon":"folder",
                                   "folders":[primary, extra, third]}));
    let plan = e.request(json!({"op":"launch-plan","harness":"agy","project_id":project["project"]["id"]}));
    assert_eq!(plan["cwd"], json!(primary));
    assert_eq!(plan["argv"], json!([e.bin.join("agy"), "--add-dir", extra, "--add-dir", third]));
    assert_eq!(plan["warnings"], json!([]));
}
