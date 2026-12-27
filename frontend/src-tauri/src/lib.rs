//! Callrizer Tauri 2 Application Entry Point with Backend Process Supervisor,
//! Native Windows System Tray, and Window Lifecycle Management.

pub mod backend_manager;
pub mod commands;
pub mod http_client;
pub mod tray;
pub mod window_lifecycle;

use std::sync::{Arc, Mutex};
use backend_manager::BackendProcessManager;
use commands::{
    exit_app, get_app_preferences, get_backend_status, get_local_token, hide_hud_window, hide_main_window,
    restart_backend, set_app_preferences, show_attention_popup, show_hud_window, show_main_window, stop_backend,
    SharedBackendManager,
};
use tauri::{Emitter, Manager};

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let backend_manager: SharedBackendManager = Arc::new(Mutex::new(BackendProcessManager::new()));
    let manager_for_setup = Arc::clone(&backend_manager);
    let manager_for_tray = Arc::clone(&backend_manager);
    let manager_for_win = Arc::clone(&backend_manager);
    let manager_for_exit = Arc::clone(&backend_manager);

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_notification::init())
        .manage(backend_manager)
        .invoke_handler(tauri::generate_handler![
            get_backend_status,
            get_local_token,
            restart_backend,
            stop_backend,
            get_app_preferences,
            set_app_preferences,
            exit_app,
            show_main_window,
            hide_main_window,
            show_attention_popup,
            show_hud_window,
            hide_hud_window
        ])
        .setup(move |app| {
            // 1. Setup native system tray
            if let Err(err) = tray::setup_tray(app, manager_for_tray) {
                eprintln!("Warning: Failed to setup system tray: {}", err);
            }

            // 2. Intercept main window close for minimize-to-tray preference
            if let Some(main_window) = app.get_webview_window("main") {
                let win = main_window.clone();
                let exit_mgr = manager_for_win;
                let app_h = app.handle().clone();

                main_window.on_window_event(move |event| {
                    if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                        let prefs = window_lifecycle::load_app_preferences();
                        if prefs.minimize_to_tray {
                            api.prevent_close();
                            let _ = win.hide();
                        } else {
                            window_lifecycle::trigger_app_exit(&app_h, &exit_mgr);
                        }
                    }
                });
            }

            // Keep the mini view available from the tray after an Alt+F4 close.
            if let Some(hud) = app.get_webview_window("hud") {
                let window = hud.clone();
                let handle = app.handle().clone();
                hud.on_window_event(move |event| {
                    if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                        api.prevent_close();
                        let _ = window.hide();
                        let _ = handle.emit_to("main", "tray-action", "hide-hud");
                    }
                });
            }

            // 3. Automatically launch and supervise the backend upon application start
            let handle = app.handle().clone();
            let _ = BackendProcessManager::start(manager_for_setup, handle);
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application");

    app.run(move |_app_handle, event| {
        if let tauri::RunEvent::ExitRequested { .. } = event {
            // Clean, graceful shutdown of the child backend process
            if let Ok(mut mgr) = manager_for_exit.lock() {
                mgr.shutdown();
            }
        }
    });
}
