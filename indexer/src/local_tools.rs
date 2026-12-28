//! Local metadata for the existing Projects window. No process or network calls.
use anyhow::{bail, ensure, Context, Result};
use serde_json::{json, Value};
use std::fs;
use std::io::Read;
use std::path::{Component, Path, PathBuf};

fn read_object(path: &Path) -> Result<Value> {
    ensure!(fs::symlink_metadata(path)?.is_file(), "Expected a regular file");
    const LIMIT: u64 = 256 * 1024;
    let mut bytes = Vec::new();
    fs::File::open(path)?.take(LIMIT + 1).read_to_end(&mut bytes)?;
    ensure!(bytes.len() <= LIMIT as usize, "File too large");
    let data: Value = serde_json::from_slice(&bytes)?;
    ensure!(data.is_object(), "Expected a JSON object");
    Ok(data)
}

fn text(value: &str) -> bool {
    !value.is_empty() && value.len() <= 160 && !value.chars().any(char::is_control)
}

fn entries(dir: &Path) -> Result<Vec<PathBuf>> {
    if !dir.exists() { return Ok(Vec::new()); }
    let mut paths = fs::read_dir(dir)?.flatten().map(|d| d.path()).take(500).collect::<Vec<_>>();
    paths.sort();
    Ok(paths)
}

fn metadata(home: &Path, action: &str) -> Result<Value> {
    let mut items = Vec::new();
    let base = if action == "skills" { home.join(".agents/skills") } else { home.join(".cache/worker-ops") };
    for p in entries(&base)? {
        if items.len() >= 150 { break; }
        let Some(name) = p.file_name().and_then(|s| s.to_str()) else { continue };
        if !text(name) || name.starts_with('.') { continue; }
        if action == "skills" {
            if name.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_'))
                && p.join("SKILL.md").is_file()
            {
                items.push(json!({"label":name, "detail":format!("~/.agents/skills/{name}/SKILL.md")}));
            }
            continue;
        }
        if !name.ends_with(".json") || name.starts_with("preview-") || name.ends_with(".round.json") { continue; }
        let Ok(record) = read_object(&p) else { continue };
        if record["backend"] == "hc" { continue; }
        let Some(cwd) = record["cwd"].as_str() else { continue };
        if !cwd.starts_with('/') || cwd.chars().any(char::is_control) || cwd.len() > 1024 { continue; }
        let role = record["role"].as_str().unwrap_or("worker");
        let title = record["name"].as_str().unwrap_or(name);
        let result = record["result"].as_str().unwrap_or("unconfirmed");
        if text(role) && text(title) && text(result) {
            items.push(json!({"label": format!("{title} · {role} · {result}"), "detail":cwd}));
        }
    }
    Ok(json!({"items":items}))
}

fn node(input: &Value, parent: &Path, root: &Path, depth: usize, count: &mut usize) -> Result<Value> {
    *count += 1;
    ensure!(depth < 6 && *count <= 32, "Workspace size limit");
    let object = input.as_object().context("Expected a pane")?;
    for key in object.keys() {
        ensure!(matches!(key.as_str(), "cwd" | "split" | "panes" | "command") ||
             (depth == 0 && key == "name"), "Unsupported workspace field: {key}");
    }
    let mut out = json!({});
    if let Some(v) = input.get("name") {
        let name = v.as_str().filter(|s| text(s)).context("Invalid tab name")?;
        out["name"] = json!(name);
    }
    let rel = match input.get("cwd") {
        None => Path::new("."),
        Some(v) => Path::new(v.as_str().context("Expected a relative directory")?),
    };
    ensure!(rel.components().all(|c| matches!(c, Component::CurDir | Component::Normal(_))), "Relative subfolders only");
    let here = parent.join(rel).canonicalize()?;
    ensure!(here.starts_with(root) && here.is_dir(), "Folder outside workspace");
    if let Some(children) = input.get("panes") {
        ensure!(input.get("command").is_none(), "Only leaf panes can start tools");
        let rows = children.as_array().filter(|v| !v.is_empty()).context("Empty split")?;
        let dir = match input.get("split") {
            None => "right",
            Some(v) => v.as_str().context("Invalid split direction")?,
        };
        ensure!(matches!(dir, "right" | "left" | "up" | "down"), "Invalid split direction");
        let mut panes = Vec::new();
        for child in rows { panes.push(node(child, &here, root, depth + 1, count)?); }
        out["split"] = json!(dir);
        out["panes"] = Value::Array(panes);
    } else {
        ensure!(input.get("split").is_none(), "Missing panes");
        out["cwd"] = json!(here);
        if let Some(cmd) = input.get("command") {
            ensure!(cmd.as_str() == Some("omp"), "Only a bare omp command is allowed");
            out["command"] = json!("omp");
        }
    }
    Ok(out)
}

fn workspace(cwd: &str) -> Result<Value> {
    ensure!(Path::new(cwd).is_absolute(), "Select a WSL working directory");
    let start = Path::new(cwd).canonicalize()?;
    ensure!(start.is_dir(), "Not a directory");
    for root in start.ancestors() {
        let dir = root.join(".tern");
        let path = dir.join("workspace.json");
        if path.exists() {
            ensure!(!dir.is_symlink(), "Linked workspace directory");
            let data = read_object(&path)?;
            let tabs = data["tabs"].as_array().context("Missing tabs")?;
            ensure!((1..=8).contains(&tabs.len()), "Expected 1 to 8 tabs");
            let mut result = Vec::new();
            let mut count = 0;
            for row in tabs { result.push(node(row, root, root, 0, &mut count)?); }
            return Ok(json!({"root":root, "tabs":result}));
        }
        if root.join(".git").exists() { break; }
    }
    bail!("No .tern/workspace.json in this project")
}

pub fn read(home: &Path, action: &str, cwd: Option<&str>) -> Result<Value> {
    match action {
        "check" => Ok(json!({"backend":"offline-wsl","protocol":1})),
        "skills" | "workers" => metadata(home, action),
        "layout" => workspace(cwd.context("Missing working directory")?),
        _ => bail!("Unknown local action"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn workspace_is_bounded_and_rejects_commands() {
        let d = tempfile::tempdir().unwrap();
        let p = d.path().canonicalize().unwrap();
        let valid = json!({"panes":[{},{"command":"omp"}]});
        assert_eq!(node(&valid,&p,&p,0,&mut 0).unwrap()["split"], "right");
        for bad in [json!({"command":"omp; exit"}), json!({"cwd":".."}), json!({"block":"other.plugin"}),
                    json!({"panes":[]}), json!({"panes":vec![json!({});33]})] {
            assert!(node(&bad,&p,&p,0,&mut 0).is_err());
        }
    }
    #[test]
    fn worker_records_exclude_body_and_credentials() {
        let d = tempfile::tempdir().unwrap();
        let base = d.path().join(".cache/worker-ops");
        fs::create_dir_all(&base).unwrap();
        fs::write(base.join("sample.json"), r#"{"cwd":"/work","role":"review","prompt":"private"}"#).unwrap();
        let rows = metadata(d.path(), "workers").unwrap();
        assert_eq!(rows["items"].as_array().unwrap().len(), 1);
        assert!(!rows.to_string().contains("private"));
    }
}
