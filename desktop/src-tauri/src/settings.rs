//! The app's own settings (settings.json in the app config folder) and where things live.

use serde::{Deserialize, Serialize};
use std::path::{Path, PathBuf};

/// Everything is optional: an unset field falls back to the environment, then to defaults.
#[derive(Debug, Clone, Default, Serialize, Deserialize, PartialEq)]
pub struct Settings {
    /// Model endpoint for new runs and chats (passed to `benchanalyst web --base-url`).
    #[serde(default)]
    pub base_url: Option<String>,
    #[serde(default)]
    pub model: Option<String>,
    /// The Python virtual environment with benchanalyst installed.
    #[serde(default)]
    pub venv: Option<String>,
    /// Runs, uploads and the lab knowledge base (`benchanalyst web --home`).
    #[serde(default)]
    pub home: Option<String>,
    /// Network drives the lab's project folders live on (storage.rs): mounted again when needed.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub shares: Vec<crate::storage::Share>,
    /// Compute servers reached over SSH (tunnel.rs): a model server's port forwarded to this machine.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub servers: Vec<crate::tunnel::Server>,
    /// The server (by name) analyses run on, through SSH (remote.rs); None: this computer.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub engine: Option<String>,
}

impl Settings {
    pub fn load(path: &Path) -> Settings {
        std::fs::read_to_string(path)
            .ok()
            .and_then(|s| serde_json::from_str(&s).ok())
            .unwrap_or_default()
    }

    pub fn save(&self, path: &Path) -> std::io::Result<()> {
        if let Some(dir) = path.parent() {
            std::fs::create_dir_all(dir)?;
        }
        let tmp = path.with_extension("json.tmp");
        std::fs::write(&tmp, serde_json::to_vec_pretty(self)?)?;
        std::fs::rename(tmp, path)
    }

    /// Empty strings from the form mean "not set".
    pub fn normalized(mut self) -> Settings {
        for f in [
            &mut self.base_url,
            &mut self.model,
            &mut self.venv,
            &mut self.home,
        ] {
            if f.as_deref().is_some_and(|s| s.trim().is_empty()) {
                *f = None;
            } else if let Some(s) = f.as_mut() {
                *s = s.trim().to_string();
            }
        }
        self
    }
}

pub fn home_dir() -> PathBuf {
    std::env::var_os("HOME")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."))
}

pub fn expand(p: &str) -> PathBuf {
    if p == "~" {
        return home_dir();
    }
    match p.strip_prefix("~/") {
        Some(rest) => home_dir().join(rest),
        None => PathBuf::from(p),
    }
}

/// The data folder: BENCHANALYST_HOME, then the setting, then ~/.bioanalyst (the CLI's default,
/// so the desktop app and `benchanalyst web` share runs and the knowledge base).
pub fn data_home(s: &Settings) -> PathBuf {
    if let Ok(h) = std::env::var("BENCHANALYST_HOME") {
        if !h.is_empty() {
            return expand(&h);
        }
    }
    s.home
        .as_deref()
        .map(expand)
        .unwrap_or_else(|| home_dir().join(".bioanalyst"))
}

fn venv_python(venv: &Path) -> PathBuf {
    if cfg!(windows) {
        venv.join("Scripts").join("python.exe")
    } else {
        venv.join("bin").join("python")
    }
}

/// The Python environment, first that has a python: BENCHANALYST_VENV, the setting, the project's
/// .venv (where this app was built from, or above the running executable), ~/.bioanalyst/venv.
pub fn find_venv(s: &Settings) -> Option<PathBuf> {
    find_own_venv(s, true).or_else(|| {
        let v = home_dir().join(".bioanalyst").join("venv");
        venv_python(&v).is_file().then_some(v)
    })
}

/// An environment the scientist or a developer chose: BENCHANALYST_VENV, the setting, a project .venv above the
/// running executable and, when `build_tree`, the .venv of the checkout this app was built from. An installer build
/// passes false: it manages ~/.bioanalyst/venv itself (`setup.rs`) and must not pick up the build machine's checkout.
pub fn find_own_venv(s: &Settings, build_tree: bool) -> Option<PathBuf> {
    let mut cands: Vec<PathBuf> = Vec::new();
    if let Ok(v) = std::env::var("BENCHANALYST_VENV") {
        if !v.is_empty() {
            cands.push(expand(&v));
        }
    }
    if let Some(v) = &s.venv {
        cands.push(expand(v));
    }
    // project/desktop/src-tauri -> project/.venv
    let manifest = Path::new(env!("CARGO_MANIFEST_DIR"));
    if let Some(project) = manifest
        .parent()
        .and_then(Path::parent)
        .filter(|_| build_tree)
    {
        cands.push(project.join(".venv"));
    }
    if let Ok(exe) = std::env::current_exe() {
        for dir in exe.ancestors().skip(1) {
            cands.push(dir.join(".venv"));
            cands.push(dir.join("project").join(".venv"));
        }
    }
    cands.into_iter().find(|v| venv_python(v).is_file())
}

pub fn python_of(venv: &Path) -> PathBuf {
    venv_python(venv)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalized_drops_blank_fields() {
        let s = Settings {
            base_url: Some("  ".into()),
            model: Some(" qwen ".into()),
            venv: None,
            home: Some(String::new()),
            ..Default::default()
        }
        .normalized();
        assert_eq!(s.base_url, None);
        assert_eq!(s.model.as_deref(), Some("qwen"));
        assert_eq!(s.home, None);
    }

    #[test]
    fn expand_tilde() {
        assert_eq!(expand("~/x"), home_dir().join("x"));
        assert_eq!(expand("/abs"), PathBuf::from("/abs"));
    }

    #[test]
    fn settings_round_trip() {
        let dir = std::env::temp_dir().join(format!("ba-settings-{}", std::process::id()));
        let p = dir.join("settings.json");
        let s = Settings {
            model: Some("m".into()),
            ..Default::default()
        };
        s.save(&p).unwrap();
        assert_eq!(Settings::load(&p), s);
        std::fs::remove_dir_all(dir).ok();
    }
}
