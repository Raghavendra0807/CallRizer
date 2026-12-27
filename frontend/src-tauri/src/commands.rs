//! Tauri IPC commands for inspecting and controlling the backend process supervisor,
//! application preferences, and window lifecycle.

use std::sync::{Arc, Mutex};
use tauri::{AppHandle, Manager, State};

use crate::backend_manager::{BackendProcessManager, BackendStatusInfo};
use crate::window_lifecycle::{
    load_app_preferences, save_app_preferences, trigger_app_exit, AppPreferences,
};

pub type SharedBackendManager = Arc<Mutex<BackendProcessManager>>;

#[tauri::command]
pub fn get_local_token(
    window: tauri::WebviewWindow,
    state: State<'_, SharedBackendManager>,
) -> Result<Option<String>, String> {
    if !matches!(window.label(), "main" | "hud" | "attention-popup") {
        return Err("Desktop window required".into());
    }
    let manager = state.lock().map_err(|e| e.to_string())?;
    let token = manager.local_token();
    if token.is_none() && (!cfg!(debug_assertions) || manager.get_status_info().managed) {
        return Err("The local backend is starting".into());
    }
    Ok(token)
}

#[tauri::command]
pub fn get_backend_status(
    state: State<'_, SharedBackendManager>,
) -> Result<BackendStatusInfo, String> {
    let mgr = state.lock().map_err(|e| e.to_string())?;
    Ok(mgr.get_status_info())
}

#[tauri::command]
pub fn restart_backend(
    state: State<'_, SharedBackendManager>,
    app_handle: AppHandle,
) -> Result<BackendStatusInfo, String> {
    // 1. Shutdown existing backend if active
    {
        let mut mgr = state.lock().map_err(|e| e.to_string())?;
        mgr.shutdown();
    }

    // 2. Restart and supervise
    BackendProcessManager::start(Arc::clone(&state), app_handle)
}

#[tauri::command]
pub fn stop_backend(
    state: State<'_, SharedBackendManager>,
) -> Result<BackendStatusInfo, String> {
    let mut mgr = state.lock().map_err(|e| e.to_string())?;
    mgr.shutdown();
    Ok(mgr.get_status_info())
}

#[tauri::command]
pub fn get_app_preferences() -> AppPreferences {
    load_app_preferences()
}

#[tauri::command]
pub fn set_app_preferences(prefs: AppPreferences) -> Result<(), String> {
    save_app_preferences(&prefs)
}

#[tauri::command]
pub fn exit_app(
    state: State<'_, SharedBackendManager>,
    app_handle: AppHandle,
) {
    trigger_app_exit(&app_handle, &state);
}

#[tauri::command]
pub fn show_main_window(app_handle: AppHandle) {
    if let Some(w) = app_handle.get_webview_window("main") {
        let _ = w.show();
        let _ = w.unminimize();
        let _ = w.set_focus();
    }
}

#[tauri::command]
pub fn hide_main_window(app_handle: AppHandle) {
    if let Some(w) = app_handle.get_webview_window("main") {
        let _ = w.hide();
    }
}

#[tauri::command]
pub fn show_attention_popup(app_handle: AppHandle) -> Result<(), String> {
    let popup = app_handle.get_webview_window("attention-popup").ok_or("Alert window unavailable")?;
    let monitor = app_handle.get_webview_window("main")
        .and_then(|main| main.current_monitor().ok().flatten())
        .or_else(|| popup.primary_monitor().ok().flatten());
    if let Some(monitor) = monitor {
        let work = monitor.work_area();
        let size = popup.outer_size().map_err(|e| e.to_string())?;
        let margin = (16.0 * monitor.scale_factor()).round() as i32;
        popup.set_position(tauri::PhysicalPosition::new(
            work.position.x + (work.size.width as i32 - size.width as i32 - margin).max(0),
            work.position.y + (work.size.height as i32 - size.height as i32 - margin).max(0),
        )).map_err(|e| e.to_string())?;
    }
    popup.show().map_err(|e| e.to_string())
}

#[tauri::command]
pub fn show_hud_window(app_handle: AppHandle) {
    if let Some(hud) = app_handle.get_webview_window("hud") {
        let _ = hud.show();
        let _ = hud.unminimize();
        let _ = hud.set_focus();
    }
}

#[tauri::command]
pub fn hide_hud_window(app_handle: AppHandle) {
    if let Some(hud) = app_handle.get_webview_window("hud") {
        let _ = hud.hide();
    }
}
