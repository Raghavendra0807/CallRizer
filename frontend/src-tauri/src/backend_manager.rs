//! Callrizer Backend Process Supervisor for Tauri 2.
//! Manages child process spawning, health-check polling, crash detection, and graceful shutdown.

use std::fs::{File, OpenOptions};
use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Emitter, Manager};

use crate::http_client::{http_get, http_post_shutdown};

#[cfg(target_os = "windows")]
use std::os::windows::process::CommandExt;

#[cfg(target_os = "windows")]
const CREATE_NO_WINDOW: u32 = 0x08000000;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum BackendStatus {
    Starting,
    Ready,
    Stopping,
    Stopped,
    Failed,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BackendStatusInfo {
    pub status: BackendStatus,
    pub host: String,
    pub port: u16,
    pub pid: Option<u32>,
    pub managed: bool,
    pub error: Option<String>,
    pub uptime_seconds: Option<f64>,
}

pub struct BackendProcessManager {
    child: Option<Child>,
    status: BackendStatus,
    managed: bool,
    error: Option<String>,
    start_time: Option<Instant>,
    pid: Option<u32>,
    app_handle: Option<AppHandle>,
    local_token: Option<String>,
}

impl BackendProcessManager {
    pub fn new() -> Self {
        Self {
            child: None,
            status: BackendStatus::Stopped,
            managed: false,
            error: None,
            start_time: None,
            pid: None,
            app_handle: None,
            local_token: None,
        }
    }

    pub fn local_token(&self) -> Option<String> {
        self.local_token.clone()
    }

    /// Retrieve the current snapshot of the backend status.
    pub fn get_status_info(&self) -> BackendStatusInfo {
        let uptime = self
            .start_time
            .map(|t| t.elapsed().as_secs_f64());

        BackendStatusInfo {
            status: self.status.clone(),
            host: "127.0.0.1".into(),
            port: 8000,
            pid: self.pid,
            managed: self.managed,
            error: self.error.clone(),
            uptime_seconds: uptime,
        }
    }

    /// Set status and notify frontend through Tauri event emission.
    fn set_status(&mut self, status: BackendStatus, error: Option<String>) {
        self.status = status;
        self.error = error;
        let info = self.get_status_info();

        if let Some(ref handle) = self.app_handle {
            let _ = handle.emit("backend-status-changed", &info);
        }
    }

    /// Resolve the standard Windows LocalAppData directory for Callrizer.
    fn get_appdata_dir() -> PathBuf {
        if let Ok(local_app_data) = std::env::var("LOCALAPPDATA") {
            PathBuf::from(local_app_data).join("Callrizer")
        } else if let Some(home) = dirs_or_home() {
            home.join("AppData").join("Local").join("Callrizer")
        } else {
            PathBuf::from("Callrizer")
        }
    }

    /// Read the ephemeral per-session shutdown authorization token.
    fn read_session_token() -> Option<String> {
        let token_path = Self::get_appdata_dir().join("session.token");
        if token_path.exists() {
            std::fs::read_to_string(token_path)
                .ok()
                .map(|s| s.trim().to_string())
        } else {
            None
        }
    }

    /// Resolve the packaged backend executable path across production and development modes.
    pub fn resolve_backend_executable(app_handle: &AppHandle) -> Result<PathBuf, String> {
        // 1. Environment variable override
        if let Ok(env_path) = std::env::var("CALLRIZER_BACKEND_BIN") {
            let p = PathBuf::from(env_path);
            if p.exists() {
                return Ok(p);
            }
        }

        // 2. Bundled resource directory (Tauri 2 production packaging)
        if let Ok(resource_dir) = app_handle.path().resource_dir() {
            let candidates = [
                resource_dir.join("resources").join("callrizer-backend").join("callrizer-backend.exe"),
                resource_dir.join("callrizer-backend").join("callrizer-backend.exe"),
            ];
            for candidate in candidates {
                if candidate.exists() {
                    return Ok(candidate);
                }
            }
        }

        // 3. Relative to currently executing Tauri binary
        if let Ok(current_exe) = std::env::current_exe() {
            if let Some(exe_dir) = current_exe.parent() {
                let candidates = [
                    exe_dir.join("callrizer-backend").join("callrizer-backend.exe"),
                    exe_dir.join("resources").join("callrizer-backend").join("callrizer-backend.exe"),
                    exe_dir.join("..").join("resources").join("callrizer-backend").join("callrizer-backend.exe"),
                ];
                for candidate in candidates {
                    if candidate.exists() {
                        return Ok(candidate);
                    }
                }
            }
        }

        // 4. Workspace dist path (development / testing fallback)
        let cwd_candidates = [
            PathBuf::from("backend/dist/callrizer-backend/callrizer-backend.exe"),
            PathBuf::from("../backend/dist/callrizer-backend/callrizer-backend.exe"),
            PathBuf::from("../../backend/dist/callrizer-backend/callrizer-backend.exe"),
        ];
        for candidate in cwd_candidates {
            if candidate.exists() {
                return Ok(candidate);
            }
        }

        Err("Could not locate packaged callrizer-backend.exe. Please ensure backend is packaged via package_backend.ps1.".into())
    }

    /// Start and supervise the backend process.
    pub fn start(
        manager_arc: Arc<Mutex<Self>>,
        app_handle: AppHandle,
    ) -> Result<BackendStatusInfo, String> {
        // 1. Check if backend is already responding on loopback port
        if cfg!(debug_assertions) && matches!(http_get("/health", Duration::from_millis(500)), Ok((200, _))) {
            let mut mgr = manager_arc.lock().map_err(|e| e.to_string())?;
            mgr.app_handle = Some(app_handle);
            mgr.managed = false; // Existing external or dev backend
            mgr.start_time = Some(Instant::now());
            mgr.set_status(BackendStatus::Ready, None);
            return Ok(mgr.get_status_info());
        }

        // 2. Prevent duplicate startup
        {
            let mut mgr = manager_arc.lock().map_err(|e| e.to_string())?;
            mgr.app_handle = Some(app_handle.clone());

            if mgr.status == BackendStatus::Starting || mgr.status == BackendStatus::Ready {
                return Ok(mgr.get_status_info());
            }

            mgr.set_status(BackendStatus::Starting, None);
        }

        // 3. Resolve binary executable path
        let exe_path = Self::resolve_backend_executable(&app_handle)?;

        // 4. Ensure log directory exists
        let log_dir = Self::get_appdata_dir().join("logs");
        std::fs::create_dir_all(&log_dir).ok();
        let log_file_path = log_dir.join("backend_process.log");

        // 5. Spawn child process
        let mut cmd = Command::new(&exe_path);
        let mut random = [0_u8; 32];
        getrandom::fill(&mut random).map_err(|_| "Could not generate a local session credential")?;
        let local_token: String = random.iter().map(|byte| format!("{byte:02x}")).collect();
        cmd.env("CALLRIZER_LOCAL_TOKEN", &local_token);
        cmd.env("CALLRIZER_ENV", "production");
        cmd.env("CALLRIZER_HOST", "127.0.0.1");
        cmd.env("CALLRIZER_PORT", "8000");
        cmd.stdout(Stdio::piped());
        cmd.stderr(Stdio::piped());

        #[cfg(target_os = "windows")]
        cmd.creation_flags(CREATE_NO_WINDOW);

        let mut child = cmd
            .spawn()
            .map_err(|e| format!("Failed to spawn backend process ({}): {}", exe_path.display(), e))?;

        let pid = child.id();

        // 6. Pipe stdout and stderr to persistent log file in background
        if let Some(stdout) = child.stdout.take() {
            let log_p = log_file_path.clone();
            thread::spawn(move || {
                let reader = BufReader::new(stdout);
                if let Ok(mut file) = OpenOptions::new().create(true).append(true).open(log_p) {
                    for line in reader.lines().flatten() {
                        let _ = writeln!(file, "[BACKEND STDOUT] {}", line);
                    }
                }
            });
        }

        if let Some(stderr) = child.stderr.take() {
            let log_p = log_file_path;
            thread::spawn(move || {
                let reader = BufReader::new(stderr);
                if let Ok(mut file) = OpenOptions::new().create(true).append(true).open(log_p) {
                    for line in reader.lines().flatten() {
                        let _ = writeln!(file, "[BACKEND STDERR] {}", line);
                    }
                }
            });
        }

        // 7. Update manager state
        {
            let mut mgr = manager_arc.lock().map_err(|e| e.to_string())?;
            mgr.child = Some(child);
            mgr.local_token = Some(local_token);
            mgr.pid = Some(pid);
            mgr.managed = true;
            mgr.start_time = Some(Instant::now());
        }

        // 8. Launch background health-check polling thread
        let mgr_clone = Arc::clone(&manager_arc);
        thread::spawn(move || {
            let start = Instant::now();
            let timeout = Duration::from_secs(15);
            let poll_interval = Duration::from_millis(250);

            while start.elapsed() < timeout {
                // Check if child exited prematurely
                {
                    if let Ok(mut mgr) = mgr_clone.lock() {
                        if let Some(ref mut child) = mgr.child {
                            if let Ok(Some(exit_status)) = child.try_wait() {
                                mgr.set_status(
                                    BackendStatus::Failed,
                                    Some(format!("Backend process exited prematurely with code: {:?}", exit_status.code())),
                                );
                                return;
                            }
                        }
                    }
                }

                // Poll health endpoint
                if let Ok((200, _)) = http_get("/health", Duration::from_millis(500)) {
                    if let Ok(mut mgr) = mgr_clone.lock() {
                        mgr.set_status(BackendStatus::Ready, None);
                    }
                    return;
                }

                thread::sleep(poll_interval);
            }

            // Timeout exceeded
            if let Ok(mut mgr) = mgr_clone.lock() {
                mgr.set_status(
                    BackendStatus::Failed,
                    Some("Backend failed to respond to /health within 15 seconds.".into()),
                );
            }
        });

        let mgr = manager_arc.lock().map_err(|e| e.to_string())?;
        Ok(mgr.get_status_info())
    }

    /// Perform a safe, controlled, and idempotent shutdown of the backend.
    pub fn shutdown(&mut self) {
        if self.status == BackendStatus::Stopped || self.status == BackendStatus::Stopping {
            return;
        }

        self.set_status(BackendStatus::Stopping, None);

        // If not managed (e.g. external development server), do not terminate external process
        if !self.managed {
            self.set_status(BackendStatus::Stopped, None);
            return;
        }

        // 1. Attempt graceful HTTP shutdown using session token
        if let Some(token) = Self::read_session_token() {
            let _ = http_post_shutdown(&token, Duration::from_secs(2));
        }

        // 2. Wait up to 5 seconds for child to terminate
        if let Some(mut child) = self.child.take() {
            let start = Instant::now();
            let max_wait = Duration::from_secs(5);
            let mut exited = false;

            while start.elapsed() < max_wait {
                match child.try_wait() {
                    Ok(Some(_)) => {
                        exited = true;
                        break;
                    }
                    Ok(None) => thread::sleep(Duration::from_millis(100)),
                    Err(_) => break,
                }
            }

            // 3. Fallback: Force kill if child did not exit cleanly
            if !exited {
                let _ = child.kill();
                let _ = child.wait();
            }
        }

        self.child = None;
        self.local_token = None;
        self.pid = None;
        self.managed = false;
        self.set_status(BackendStatus::Stopped, None);
    }
}

fn dirs_or_home() -> Option<PathBuf> {
    std::env::var("USERPROFILE")
        .or_else(|_| std::env::var("HOME"))
        .ok()
        .map(PathBuf::from)
}

