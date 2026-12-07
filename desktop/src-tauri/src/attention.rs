//! Getting the scientist's attention when an analysis they are not looking at needs them (ui/attention.js decides
//! when). Core window APIs only, no plugin: the Dock icon bounces (the taskbar button flashes on Windows), the Dock
//! badge counts the analyses waiting for an answer, and, when Settings › Notifications says so, the window comes to the
//! front. Native notifications need tauri-plugin-notification, which this shell does not have (desktop/README.md).

use tauri::{AppHandle, Manager, UserAttentionType, WebviewWindow};

type Res<T> = Result<T, String>;

fn main_window(app: &AppHandle) -> Res<WebviewWindow> {
    app.get_webview_window("main")
        .ok_or_else(|| "the main window is not open".to_string())
}

/// Bounce the Dock icon once (Informational) or until the app is activated (Critical); flash the taskbar on Windows.
/// Nothing happens while the window is in front.
#[tauri::command]
pub fn request_attention(app: AppHandle, critical: Option<bool>) -> Res<()> {
    let w = main_window(&app)?;
    if w.is_focused().unwrap_or(false) {
        return Ok(());
    }
    let kind = if critical.unwrap_or(false) {
        UserAttentionType::Critical
    } else {
        UserAttentionType::Informational
    };
    w.request_user_attention(Some(kind))
        .map_err(|e| e.to_string())
}

/// Bring the window to the front (un-minimised, shown, focused). It takes the focus from the app in front, so the
/// interface calls it only when the scientist chose "Notify and bring to front".
#[tauri::command]
pub fn bring_to_front(app: AppHandle) -> Res<()> {
    let w = main_window(&app)?;
    if w.is_minimized().unwrap_or(false) {
        w.unminimize().map_err(|e| e.to_string())?;
    }
    w.show().map_err(|e| e.to_string())?;
    w.set_focus().map_err(|e| e.to_string())
}

/// The Dock badge: how many analyses wait for an answer (none: no badge). macOS and Linux; Windows has no badge count.
#[tauri::command]
pub fn set_attention_badge(app: AppHandle, count: u32) -> Res<()> {
    let w = main_window(&app)?;
    #[cfg(any(target_os = "macos", target_os = "linux"))]
    {
        let n = if count > 0 { Some(i64::from(count)) } else { None };
        w.set_badge_count(n).map_err(|e| e.to_string())
    }
    #[cfg(not(any(target_os = "macos", target_os = "linux")))]
    {
        let _ = (w, count);
        Ok(())
    }
}
