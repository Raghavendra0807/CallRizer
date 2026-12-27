//! Window lifecycle management and persistent desktop application preferences.

use std::fs::{self, File};
use std::io::Write;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Manager, WebviewWindow};

use crate::commands::SharedBackendManager;

static EXIT_IN_PROGRESS: AtomicBool = AtomicBool::new(false);

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AppPreferences {
    pub minimize_to_tray: bool,
    pub run_on_startup: bool,
}

impl Default for AppPreferences {
    fn default() -> Self {
        Self {
            minimize_to_tray: true,
            run_on_startup: false,
        }
    }
}

pub fn get_config_path() -> PathBuf {
    let base = if let Ok(local_app_data) = std::env::var("LOCALAPPDATA") {
        PathBuf::from(local_app_data).join("Callrizer")
    } else {
        PathBuf::from("Callrizer")
    };
    base.join("config.json")
}

pub fn load_app_preferences() -> AppPreferences {
    let path = get_config_path();
    if path.exists() {
        if let Ok(content) = fs::read_to_string(&path) {
            if let Ok(prefs) = serde_json::from_str::<AppPreferences>(&content) {
                return prefs;
            }
        }
    }
    AppPreferences::default()
}

pub fn save_app_preferences(prefs: &AppPreferences) -> Result<(), String> {
    let path = get_config_path();
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let json = serde_json::to_string_pretty(prefs).map_err(|e| e.to_string())?;
    let mut file = File::create(&path).map_err(|e| e.to_string())?;
    file.write_all(json.as_bytes()).map_err(|e| e.to_string())?;
    Ok(())
}

/// Trigger clean, idempotent application exit across native child processes and Tauri shell.
pub fn trigger_app_exit(app_handle: &AppHandle, backend_manager: &SharedBackendManager) {
    if EXIT_IN_PROGRESS.swap(true, Ordering::SeqCst) {
        // Exit already underway
        return;
    }

    // 1. Gracefully shutdown backend process (audio, transcription, WebSockets, session token)
    if let Ok(mut mgr) = backend_manager.lock() {
        mgr.shutdown();
    }

    // 2. Hide and close all open windows
    for (_, window) in app_handle.webview_windows() {
        let _ = window.hide();
        let _ = window.close();
    }

    // 3. Exit the Tauri application process cleanly
    app_handle.exit(0);
}

