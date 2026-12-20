//! bioanalyst:// links. A notebook page that BioAnalyst sent to BioManager carries a link such as
//! `bioanalyst://run/20261216-3?experiment=2&server=https%3A%2F%2Flab.example.org`; Info.plist registers the scheme,
//! macOS hands the link to the app (RunEvent::Opened, also when it starts the app for it), and the interface opens
//! the analysis it names (`openLink` in ui/biomanager.js). BioManager's Analyse in BioAnalyst sends
//! `bioanalyst://experiment/2?server=…`, which opens that experiment's page here. Links wait here until the interface takes them, so one
//! that arrives before the window has loaded is not lost.

use std::sync::Mutex;
use tauri::{AppHandle, Emitter, Manager};

pub const SCHEME: &str = "bioanalyst";

#[derive(Default)]
pub struct Pending(Mutex<Vec<String>>);

/// Only this app's own links, at most 2 KB each; anything else macOS sends is ignored.
pub fn ours(urls: &[String]) -> Vec<String> {
    urls.iter()
        .filter(|u| u.len() <= 2048 && u.to_ascii_lowercase().starts_with(&format!("{SCHEME}://")))
        .cloned()
        .collect()
}

/// Called with the links macOS opened the app with: keep them, tell the interface, bring the window forward.
pub fn opened(app: &AppHandle, urls: Vec<String>) {
    let links = ours(&urls);
    if links.is_empty() {
        return;
    }
    // a panic here would cross macOS's Apple Event handler and abort the app: no unwrap on state
    let Some(pending) = app.try_state::<Pending>() else {
        return;
    };
    pending
        .0
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .extend(links);
    let _ = app.emit("open-link", ());
    if let Some(w) = app.get_webview_window("main") {
        let _ = w.unminimize();
        let _ = w.show();
        let _ = w.set_focus();
    }
}

/// The links not yet shown, oldest first (the interface calls this when it is ready and on each "open-link").
#[tauri::command]
pub fn take_links(state: tauri::State<'_, Pending>) -> Vec<String> {
    std::mem::take(&mut *state.0.lock().unwrap_or_else(|e| e.into_inner()))
}

/// A web address the interface links to (BioManager's pages: an experiment, an animal, a notebook page), opened in
/// the default browser. The window itself opens no second window (no new-window handler), so a link with
/// target="_blank" did nothing before; ui/app.js sends every such link here. Only http and https.
#[tauri::command]
pub fn open_external(url: String) -> Result<(), String> {
    let lower = url.to_ascii_lowercase();
    if url.len() > 4096 || !(lower.starts_with("http://") || lower.starts_with("https://")) {
        return Err("only web addresses (http, https) open from here".into());
    }
    #[cfg(target_os = "macos")]
    let mut cmd = std::process::Command::new("/usr/bin/open");
    #[cfg(all(unix, not(target_os = "macos")))]
    let mut cmd = std::process::Command::new("xdg-open");
    #[cfg(windows)]
    let mut cmd = {
        let mut c = std::process::Command::new("rundll32");
        c.arg("url.dll,FileProtocolHandler");
        c
    };
    cmd.arg(&url).spawn().map(|_| ()).map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_web_addresses_open_outside() {
        assert!(open_external("file:///etc/passwd".into()).is_err());
        assert!(open_external("bioanalyst://run/x".into()).is_err());
        assert!(open_external("javascript:alert(1)".into()).is_err());
    }

    #[test]
    fn only_our_links() {
        let got = ours(&[
            "bioanalyst://run/20261216-3?experiment=2".into(),
            "BIOANALYST://run/x".into(),
            "file:///Users/x/data.fcs".into(),
            "https://biomanager.org".into(),
            format!("bioanalyst://run/{}", "x".repeat(3000)),
        ]);
        assert_eq!(
            got,
            [
                "bioanalyst://run/20261216-3?experiment=2",
                "BIOANALYST://run/x"
            ]
        );
    }
}
