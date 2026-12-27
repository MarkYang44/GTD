//! Keep the scheduler independent of a hidden (and possibly suspended) WebView.
use crate::backend::Connection;
use serde_json::Value;
use std::sync::Mutex;
use std::time::Duration;
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::{AppHandle, Manager};
use tauri_plugin_notification::NotificationExt;

pub const ID: &str = "gtd";
#[derive(Default)]
pub struct Monitor(Mutex<Option<tauri::async_runtime::JoinHandle<()>>>);

pub fn show(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

fn summary(last: &[u64; 3], current: &[u64; 3], zh: bool) -> String {
    let labels = if zh {
        ["项已完成", "项失败", "项订阅更新"]
    } else {
        ["completed", "failed", "new in subscriptions"]
    };
    labels
        .iter()
        .enumerate()
        .filter_map(|(i, label)| {
            let n = current[i].saturating_sub(last[i]);
            (n > 0).then(|| format!("{n} {label}"))
        })
        .collect::<Vec<_>>()
        .join(" · ")
}

pub fn configure(app: &AppHandle, connection: Connection, settings: &Value) -> tauri::Result<()> {
    let state = app.state::<Monitor>();
    let mut monitor = state.0.lock().unwrap();
    if let Some(worker) = monitor.take() {
        worker.abort();
    }
    if let Some(tray) = app.remove_tray_by_id(ID) {
        let _ = tray.set_visible(false);
    }
    if settings["background"] != true {
        return Ok(());
    }

    let zh = settings["language"] == "zh";
    let notify = settings["notifications"] == true;
    let label = |en, cn| if zh { cn } else { en };
    let open = MenuItem::with_id(
        app,
        "gtd-show",
        label("Show GTD", "打开 GTD"),
        true,
        None::<&str>,
    )?;
    let status = MenuItem::new(
        app,
        label("Checking queue…", "正在读取队列…"),
        false,
        None::<&str>,
    )?;
    let quit = MenuItem::with_id(
        app,
        "gtd-quit",
        label("Quit GTD", "退出 GTD"),
        true,
        None::<&str>,
    )?;
    let menu = Menu::with_items(
        app,
        &[&open, &status, &PredefinedMenuItem::separator(app)?, &quit],
    )?;
    TrayIconBuilder::with_id(ID)
        .icon(
            app.default_window_icon()
                .expect("packaged GTD icon")
                .clone(),
        )
        .tooltip("GTD")
        .menu(&menu)
        .show_menu_on_left_click(true)
        .build(app)?;

    let app = app.clone();
    *monitor = Some(tauri::async_runtime::spawn(async move {
        let mut last = None;
        let mut previous = String::new();
        loop {
            let text = match connection.api("/api/desktop/activity", None).await {
                Ok(info) => {
                    let count = |key: &str| info[key].as_u64().unwrap_or_default();
                    let (active, queued) = (count("active"), count("queued"));
                    let current = [count("completed"), count("failed"), count("updates")];
                    if let Some(old) = last.replace(current) {
                        let message = summary(&old, &current, zh);
                        if notify
                            && !message.is_empty()
                            && app
                                .get_webview_window("main")
                                .is_some_and(|window| matches!(window.is_visible(), Ok(false)))
                        {
                            // Only counts on the lock screen, never a URL, filename or cookie.
                            let _ = app
                                .notification()
                                .builder()
                                .title("GTD")
                                .body(message)
                                .show();
                        }
                    }
                    if zh {
                        format!("{active} 项进行中 · {queued} 项排队")
                    } else {
                        format!("{active} active · {queued} queued")
                    }
                }
                Err(_) if zh => "服务不可用".to_owned(),
                Err(_) => "Service unavailable".to_owned(),
            };
            if text != previous {
                let _ = status.set_text(&text);
                previous = text;
            }
            tokio::time::sleep(Duration::from_secs(10)).await;
        }
    }));
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::summary;

    #[test]
    fn aggregate_only_new_events() {
        assert_eq!(summary(&[8, 2, 1], &[8, 2, 1], true), "");
        assert_eq!(
            summary(&[8, 2, 1], &[9, 1, 5], false),
            "1 completed · 4 new in subscriptions"
        );
        assert_eq!(summary(&[1, 0, 3], &[1, 1, 3], true), "1 项失败");
    }
}
