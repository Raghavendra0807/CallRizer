//! Callrizer System Tray Integration and Menu Action Handlers for Tauri 2.

use std::time::Duration;
use tauri::menu::{MenuBuilder, MenuItemBuilder, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager};

use crate::commands::SharedBackendManager;
use crate::http_client::{http_patch, http_post};
use crate::window_lifecycle::trigger_app_exit;

/// Setup the native Windows system tray icon and menu.
pub fn setup_tray(
    app: &tauri::App,
    backend_manager: SharedBackendManager,
) -> Result<(), Box<dyn std::error::Error>> {
    let open_item = MenuItemBuilder::with_id("open", "Open CallRizer").build(app)?;
    let show_hud_item = MenuItemBuilder::with_id("show_hud", "Show mini view").build(app)?;
    let hide_hud_item = MenuItemBuilder::with_id("hide_hud", "Hide mini view").build(app)?;
    let start_capture_item =
        MenuItemBuilder::with_id("start_capture", "Start Audio Capture").build(app)?;
    let stop_capture_item =
        MenuItemBuilder::with_id("stop_capture", "Stop Audio Capture").build(app)?;
    let enable_quiet_item =
        MenuItemBuilder::with_id("enable_quiet", "Enable Quiet Mode").build(app)?;
    let disable_quiet_item =
        MenuItemBuilder::with_id("disable_quiet", "Disable Quiet Mode").build(app)?;
    let settings_item = MenuItemBuilder::with_id("settings", "Settings").build(app)?;
    let separator = PredefinedMenuItem::separator(app)?;
    let exit_item = MenuItemBuilder::with_id("exit", "Exit").build(app)?;

    let menu = MenuBuilder::new(app)
        .items(&[
            &open_item,
            &show_hud_item,
            &hide_hud_item,
            &start_capture_item,
            &stop_capture_item,
            &enable_quiet_item,
            &disable_quiet_item,
            &settings_item,
            &separator,
            &exit_item,
        ])
        .build()?;

    let backend_manager_for_menu = backend_manager.clone();

    let mut builder = TrayIconBuilder::new()
        .tooltip("CallRizer")
        .menu(&menu)
        .on_menu_event(move |app_handle, event| {
            let backend_mgr = backend_manager_for_menu.clone();
            handle_tray_menu_action(app_handle, event.id.as_ref(), &backend_mgr);
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                let app = tray.app_handle();
                if let Some(window) = app.get_webview_window("main") {
                    if let Ok(visible) = window.is_visible() {
                        if visible {
                            let _ = window.hide();
                        } else {
                            let _ = window.show();
                            let _ = window.unminimize();
                            let _ = window.set_focus();
                        }
                    }
                }
            }
        });

    if let Some(icon) = app.default_window_icon() {
        builder = builder.icon(icon.clone());
    }

    builder.build(app)?;
    Ok(())
}

fn handle_tray_menu_action(
    app_handle: &AppHandle,
    action_id: &str,
    backend_manager: &SharedBackendManager,
) {
    match action_id {
        "open" => {
            if let Some(window) = app_handle.get_webview_window("main") {
                let _ = window.show();
                let _ = window.unminimize();
                let _ = window.set_focus();
            }
        }
        "show_hud" => {
            if let Some(hud) = app_handle.get_webview_window("hud") {
                let _ = hud.show();
                let _ = hud.unminimize();
                let _ = hud.set_focus();
            }
            let _ = app_handle.emit("tray-action", "show-hud");
        }
        "hide_hud" => {
            if let Some(hud) = app_handle.get_webview_window("hud") {
                let _ = hud.hide();
            }
            let _ = app_handle.emit("tray-action", "hide-hud");
        }
        "start_capture" => {
            let app_h = app_handle.clone();
            let token = backend_manager.lock().ok().and_then(|manager| manager.local_token());
            std::thread::spawn(move || {
                match http_post("/audio/start", "{}", Duration::from_secs(12), token.as_deref()) {
                    Ok((200, _)) => {
                        let _ = app_h.emit("tray-action", "start-capture-success");
                    }
                    Ok((code, body)) => {
                        let _ = app_h.emit(
                            "tray-action-error",
                            format!("Start capture failed (HTTP {}): {}", code, body),
                        );
                    }
                    Err(err) => {
                        let _ = app_h.emit(
                            "tray-action-error",
                            format!("Cannot connect to backend: {}", err),
                        );
                    }
                }
            });
        }
        "stop_capture" => {
            let app_h = app_handle.clone();
            let token = backend_manager.lock().ok().and_then(|manager| manager.local_token());
            std::thread::spawn(move || {
                match http_post("/audio/stop", "{}", Duration::from_secs(12), token.as_deref()) {
                    Ok((200, _)) => {
                        let _ = app_h.emit("tray-action", "stop-capture-success");
                    }
                    Ok((code, body)) => {
                        let _ = app_h.emit(
                            "tray-action-error",
                            format!("Stop capture failed (HTTP {}): {}", code, body),
                        );
                    }
                    Err(err) => {
                        let _ = app_h.emit(
                            "tray-action-error",
                            format!("Cannot connect to backend: {}", err),
                        );
                    }
                }
            });
        }
        "enable_quiet" => {
            let app_h = app_handle.clone();
            let token = backend_manager.lock().ok().and_then(|manager| manager.local_token());
            std::thread::spawn(move || {
                let payload = r#"{"quiet_mode": true}"#;
                match http_patch("/attention/preferences", payload, Duration::from_secs(12), token.as_deref()) {
                    Ok((200, _)) => {
                        let _ = app_h.emit("tray-action", "enable-quiet-success");
                    }
                    Ok((code, body)) => {
                        let _ = app_h.emit(
                            "tray-action-error",
                            format!("Quiet mode failed (HTTP {}): {}", code, body),
                        );
                    }
                    Err(err) => {
                        let _ = app_h.emit(
                            "tray-action-error",
                            format!("Cannot connect to backend: {}", err),
                        );
                    }
                }
            });
        }
        "disable_quiet" => {
            let app_h = app_handle.clone();
            let token = backend_manager.lock().ok().and_then(|manager| manager.local_token());
            std::thread::spawn(move || {
                let payload = r#"{"quiet_mode": false}"#;
                match http_patch("/attention/preferences", payload, Duration::from_secs(12), token.as_deref()) {
                    Ok((200, _)) => {
                        let _ = app_h.emit("tray-action", "disable-quiet-success");
                    }
                    Ok((code, body)) => {
                        let _ = app_h.emit(
                            "tray-action-error",
                            format!("Disable quiet mode failed (HTTP {}): {}", code, body),
                        );
                    }
                    Err(err) => {
                        let _ = app_h.emit(
                            "tray-action-error",
                            format!("Cannot connect to backend: {}", err),
                        );
                    }
                }
            });
        }
        "settings" => {
            if let Some(window) = app_handle.get_webview_window("main") {
                let _ = window.show();
                let _ = window.unminimize();
                let _ = window.set_focus();
            }
            let _ = app_handle.emit("tray-action", "open-settings");
        }
        "exit" => {
            trigger_app_exit(app_handle, backend_manager);
        }
        _ => {}
    }
}

