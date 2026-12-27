#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod backend;
mod background;

use backend::{media_tool, Backend, Connection};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tauri::webview::NewWindowResponse;
use tauri::{AppHandle, Manager, RunEvent, State, WebviewWindowBuilder};
use tauri_plugin_dialog::DialogExt;
use tauri_plugin_opener::OpenerExt;

type Service = Mutex<Result<Backend, String>>;

#[tauri::command]
fn renderer_ready(ready: State<'_, Arc<AtomicBool>>) {
    ready.store(true, Ordering::Release);
}

#[tauri::command]
async fn api(
    app: AppHandle,
    state: State<'_, Service>,
    path: String,
    body: Option<Value>,
) -> Result<Value, String> {
    let connection = {
        let service = state
            .lock()
            .map_err(|_| "GTD backend state is unavailable.")?;
        service.as_ref().map_err(Clone::clone)?.connection.clone()
    };
    let configure = path == "/api/desktop/settings"
        && body.as_ref().is_none_or(|v| {
            ["language", "background", "notifications"]
                .iter()
                .any(|k| v.get(*k).is_some())
        });
    let mut result = connection.api(&path, body).await?;
    if configure && background::configure(&app, connection, &result).is_err() {
        result["tray_error"] = json!(true);
    }
    Ok(result)
}

#[tauri::command]
async fn pick_path(
    app: AppHandle,
    kind: String,
    initial_dir: Option<PathBuf>,
) -> Result<Option<PathBuf>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let mut chooser = app.dialog().file();
        if let Some(directory) = initial_dir.filter(|dir| dir.is_absolute() && dir.is_dir()) {
            chooser = chooser.set_directory(directory);
        }
        let selection = match kind.as_str() {
            "folder" => chooser.blocking_pick_folder(),
            "video" => chooser
                .add_filter(
                    "Video",
                    &[
                        "mp4", "m4v", "mov", "mkv", "webm", "avi", "ts", "mpg", "mpeg", "flv",
                        "wmv", "ogv",
                    ],
                )
                .blocking_pick_file(),
            "cookie" => chooser.add_filter("Cookies", &["txt"]).blocking_pick_file(),
            _ => return Err("Unknown file selection mode.".into()),
        };
        selection
            .map(|path| path.into_path().map_err(|e| e.to_string()))
            .transpose()
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
fn reveal_path(app: AppHandle, path: PathBuf) -> Result<(), String> {
    if !path.is_absolute() {
        return Err("Expected an absolute path.".into());
    }
    let metadata = path
        .metadata()
        .map_err(|e| format!("Could not find the file or folder: {e}"))?;
    let opener = app.opener();
    if metadata.is_dir() {
        opener.open_path(path.to_string_lossy(), None::<&str>)
    } else if metadata.is_file() {
        opener.reveal_item_in_dir(path)
    } else {
        return Err("Expected a file or folder.".into());
    }
    .map_err(|e| e.to_string())
}

/// Opens a task's source page in the default browser. Only web links are accepted.
#[tauri::command]
fn open_link(app: AppHandle, url: String) -> Result<(), String> {
    let link = tauri::Url::parse(&url).map_err(|_| "Expected a web link.".to_string())?;
    if !matches!(link.scheme(), "http" | "https") || link.host_str().is_none() {
        return Err("Only http and https links can be opened.".into());
    }
    app.opener()
        .open_url(link.as_str(), None::<&str>)
        .map_err(|e| e.to_string())
}

fn stop_backend(app: &AppHandle) {
    if let Some(state) = app.try_state::<Service>() {
        if let Ok(mut guard) = state.lock() {
            let old = std::mem::replace(&mut *guard, Err("GTD is shutting down.".into()));
            if let Ok(backend) = old {
                backend.stop();
            }
        }
    }
}

async fn smoke_test(
    app: &AppHandle,
    connection: Connection,
    runtime: &Path,
    root: &Path,
) -> Result<(), String> {
    let capabilities = connection.api("/api/capabilities", None).await?;
    if capabilities["default_download_dir"].as_str().is_none() {
        return Err("Backend did not report a download folder.".into());
    }
    let diagnostics = connection
        .api("/api/desktop/diagnostics", Some(json!({})))
        .await?;
    if diagnostics["current"] != env!("CARGO_PKG_VERSION")
        || diagnostics["engine"].as_str().is_none()
        || diagnostics["folder"]["status"] == "blocked"
    {
        return Err("Desktop diagnostics could not verify the runtime or output folder.".into());
    }
    if !cfg!(debug_assertions) {
        for tool in ["ffmpeg", "ffprobe", "node", "aria2c"] {
            if diagnostics["tools"][tool].as_str().is_none() {
                return Err(format!("Packaged {tool} did not report its version."));
            }
        }
        if diagnostics["ejs"].as_str().is_none() {
            return Err("Packaged yt-dlp-ejs is unavailable.".into());
        }
    }
    // Use only the disposable smoke-test profile. Exercise both IPC routes
    // and verify that a packaged backend has the full naming / preset stack.
    let profile = json!({
        "quality":"720p", "codec":"h264", "template":"{index} {title} [{quality}]"
    });
    let plan = connection
        .api("/api/output-plan", Some(json!({"output_options":profile})))
        .await?;
    if plan["sample"] != true || plan["filename"] != "001 Ocean Light [720p].mp4" {
        return Err("The packaged filename planner returned an unexpected result.".into());
    }
    let captions = connection
        .api(
            "/api/output-plan",
            Some(json!({"media_type":"subtitle", "output_options":{
                "start":"00:10.5", "end":"1:12", "language":"en", "secondary":"zh-Hans"
            }})),
        )
        .await?;
    if captions["filename"] != "Ocean Light [00-00-10.5_00-01-12].en.zh-hans.srt" {
        return Err("Packaged clip and subtitle options did not round trip.".into());
    }
    let preset = json!({"name":"旅行", "output_options":profile});
    connection
        .api("/api/desktop/settings", Some(json!({"presets":[preset]})))
        .await?;
    let prefs = connection.api("/api/desktop/settings", None).await?;
    if prefs["presets"][0]["output_options"] != profile {
        return Err("Desktop presets did not survive a settings round trip.".into());
    }
    if connection.api("/api/desktop/subscriptions", None).await?["items"] != json!([]) {
        return Err("Expected an empty test subscription profile.".into());
    }
    let enabled = connection
        .api("/api/desktop/settings", Some(json!({"background":true})))
        .await?;
    background::configure(app, connection.clone(), &enabled).map_err(|e| e.to_string())?;
    if app.tray_by_id(background::ID).is_none() {
        return Err("Background menu was not registered.".into());
    }
    app.get_webview_window("main")
        .ok_or("No test window")?
        .close()
        .map_err(|e| e.to_string())?;
    // Exercise the packaged preflight without network access or the user's sessions.
    let expired = root.join("过期 cookies.txt");
    std::fs::write(
        &expired,
        "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t1\tSID\ttest\n",
    )
    .map_err(|e| e.to_string())?;
    let import = connection
        .api(
            "/api/desktop/cookies",
            Some(json!({"platform":"youtube", "path":expired})),
        )
        .await?;
    if import["rejected"] != "expired" {
        return Err("An expired cookie file was not rejected.".into());
    }
    let check = connection
        .api(
            "/api/desktop/cookie-check",
            Some(json!({"inputs":["https://youtu.be/example"]})),
        )
        .await?;
    if check["checks"] != json!([{"platform":"youtube", "status":"missing"}]) {
        return Err("Cookie preflight found a rejected session.".into());
    }
    let input = root.join("媒体 smoke test.mp4");
    let ffmpeg = media_tool(runtime, "ffmpeg");
    #[cfg(debug_assertions)]
    let ffmpeg = if ffmpeg.is_file() {
        ffmpeg
    } else {
        PathBuf::from("ffmpeg")
    };
    let mut command = Command::new(ffmpeg);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(windows_sys::Win32::System::Threading::CREATE_NO_WINDOW);
    }
    let status = command
        .args([
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=320x240:r=25",
            "-f",
            "lavfi",
            "-i",
            "sine",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=820",
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-map",
            "2:a",
            "-t",
            "1.5",
            "-c:v",
            "mpeg4",
            "-c:a",
            "aac",
        ])
        .arg(&input)
        .stdin(Stdio::null())
        .status()
        .map_err(|e| format!("Could not run FFmpeg: {e}"))?;
    if !status.success() {
        return Err("FFmpeg failed to generate a test clip.".into());
    }
    let info = connection
        .api("/api/desktop/media", Some(json!({"path": input})))
        .await?;
    if info["tracks"].as_array().map(Vec::len) != Some(2)
        || !info["frame"]
            .as_str()
            .is_some_and(|f| f.starts_with("data:image/jpeg;base64,"))
    {
        return Err("Missing audio tracks or preview frame.".into());
    }
    for (kind, options, expected) in [
        ("audio", json!({"tracks":"all"}), 2),
        (
            "video",
            json!({"crop":"1:1", "start":0.2, "end":1, "tracks":"mute"}),
            1,
        ),
    ] {
        let batch = connection
            .api(
                "/api/desktop/extract",
                Some(json!({
                    "path": input, "stamp":info["stamp"], "media_type":kind,
                    "audio_format":if kind == "audio" { "mp3" } else { "source" }, "options":options
                })),
            )
            .await?;
        let id = batch["batch_id"].as_str().ok_or("No media batch.")?;
        let state = tokio::time::timeout(Duration::from_secs(30), async {
            loop {
                let state = connection.api(&format!("/api/batch/{id}"), None).await?;
                if state["all_done"] == true {
                    return Ok::<_, String>(state);
                }
                tokio::time::sleep(Duration::from_millis(200)).await;
            }
        })
        .await
        .map_err(|_| "Media export timed out.")??;
        let tasks = state["tasks"].as_array().ok_or("Missing media tasks.")?;
        if tasks.len() != expected {
            return Err("Incorrect number of exports.".into());
        }
        for task in tasks {
            let file = &task["result"]["filepath"];
            if task["status"] != "completed"
                || !file.as_str().is_some_and(|p| Path::new(p).is_file())
            {
                return Err(format!("Media smoke test failed: {}", task["error"]));
            }
            if kind == "video" {
                let out = connection
                    .api("/api/desktop/media", Some(json!({"path":file})))
                    .await?;
                if out["width"] != 240
                    || out["height"] != 240
                    || out["tracks"] != json!([])
                    || !out["duration"]
                        .as_f64()
                        .is_some_and(|d| (0.65..=0.95).contains(&d))
                {
                    return Err("Incorrect crop, trim or audio selection.".into());
                }
            } else if task["result"]["format"] != "MP3" {
                return Err("Expected MP3 tracks.".into());
            }
        }
    }
    let library = connection.api("/api/desktop/library", None).await?;
    let items = library["items"].as_array().ok_or("No library.")?;
    if items.len() != 3
        || items.iter().any(|i| i["bytes"].as_u64().unwrap_or(0) == 0)
        || connection.api("/api/desktop/activity", None).await?["completed"] != 3
        || app.get_webview_window("main").is_none()
    {
        return Err("Background exports did not reach the media library.".into());
    }
    let disabled = connection
        .api("/api/desktop/settings", Some(json!({"background":false})))
        .await?;
    background::configure(app, connection.clone(), &disabled).map_err(|e| e.to_string())?;
    if app.tray_by_id(background::ID).is_some() {
        return Err("Background menu was not removed.".into());
    }
    Ok(())
}

fn main() {
    let smoke = std::env::args_os().any(|arg| arg == "--smoke-test");
    let mut builder = tauri::Builder::default();
    if !smoke {
        builder = builder.plugin(tauri_plugin_single_instance::init(|app, _, _| {
            background::show(app)
        }));
    }

    builder
        .manage(background::Monitor::default())
        .plugin(tauri_plugin_notification::init())
        .on_menu_event(|app, event| match event.id.as_ref() {
            "gtd-show" => background::show(app),
            "gtd-quit" => app.exit(0),
            _ => {}
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                if window.label() == "main"
                    && window.app_handle().tray_by_id(background::ID).is_some()
                    && window.hide().is_ok()
                {
                    api.prevent_close();
                }
            }
        })
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .invoke_handler(tauri::generate_handler![
            api,
            pick_path,
            reveal_path,
            open_link,
            renderer_ready
        ])
        .setup(move |app| {
            let runtime = app.path().resource_dir()?.join("runtime");
            let smoke_data = smoke.then(tempfile::tempdir).transpose()?;
            let (data, downloads) = if let Some(folder) = &smoke_data {
                (
                    folder.path().join("App Data 应用"),
                    folder.path().join("Downloads 下载"),
                )
            } else {
                let data = app.path().app_local_data_dir()?;
                let downloads = app
                    .path()
                    .download_dir()
                    .unwrap_or_else(|_| data.clone())
                    .join("GTD");
                (data, downloads)
            };

            let backend = Backend::launch(&runtime, &data, &downloads);
            let connection = backend
                .as_ref()
                .map(|b| b.connection.clone())
                .map_err(Clone::clone);
            app.manage(Service::new(backend));
            let ready = Arc::new(AtomicBool::new(false));
            app.manage(ready.clone());
            let window = WebviewWindowBuilder::from_config(app, &app.config().app.windows[0])?
                .on_navigation(|url| {
                    matches!(
                        (url.scheme(), url.host_str()),
                        ("tauri", Some("localhost")) | ("http" | "https", Some("tauri.localhost"))
                    )
                })
                .on_new_window(|_, _| NewWindowResponse::Deny)
                .visible(!smoke)
                .build()?;
            if let Some(folder) = smoke_data {
                let app = window.app_handle().clone();
                tauri::async_runtime::spawn(async move {
                    let result = match connection {
                        Ok(connection) => {
                            let loaded = tokio::time::timeout(Duration::from_secs(15), async {
                                while !ready.load(Ordering::Acquire) {
                                    tokio::time::sleep(Duration::from_millis(100)).await;
                                }
                            })
                            .await;
                            match loaded {
                                Ok(()) => {
                                    smoke_test(&app, connection, &runtime, folder.path()).await
                                }
                                Err(_) => {
                                    Err("The GTD window could not initialize the renderer.".into())
                                }
                            }
                        }
                        Err(err) => Err(err),
                    };
                    stop_backend(&app);
                    drop(folder);
                    match result {
                        Ok(()) => {
                            println!("GTD desktop smoke test passed");
                            app.exit(0);
                        }
                        Err(err) => {
                            eprintln!("{err}");
                            app.exit(1);
                        }
                    }
                });
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("could not initialize GTD")
        .run(|app, event| {
            #[cfg(target_os = "macos")]
            if let RunEvent::Reopen { .. } = event {
                background::show(app);
            }
            if let RunEvent::Exit = event {
                stop_backend(app);
            }
        });
}
