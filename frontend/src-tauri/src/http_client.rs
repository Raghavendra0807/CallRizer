//! Lightweight standard library HTTP client for localhost backend health checking and shutdown.

use std::io::{Read, Write};
use std::net::TcpStream;
use std::time::Duration;

/// Execute a synchronous HTTP GET request strictly to loopback 127.0.0.1:8000.
pub fn http_get(path: &str, timeout: Duration) -> Result<(u16, String), String> {
    let addr = "127.0.0.1:8000"
        .parse()
        .map_err(|e: std::net::AddrParseError| e.to_string())?;

    let mut stream = TcpStream::connect_timeout(&addr, timeout).map_err(|e| e.to_string())?;
    stream.set_read_timeout(Some(timeout)).ok();
    stream.set_write_timeout(Some(timeout)).ok();

    let request = format!(
        "GET {} HTTP/1.1\r\nHost: 127.0.0.1:8000\r\nUser-Agent: Callrizer-Tauri/0.1.0\r\nConnection: close\r\n\r\n",
        path
    );

    stream
        .write_all(request.as_bytes())
        .map_err(|e| e.to_string())?;

    let mut response = String::new();
    stream
        .read_to_string(&mut response)
        .map_err(|e| e.to_string())?;

    parse_http_response(&response)
}

/// Execute a synchronous HTTP POST request strictly to loopback 127.0.0.1:8000.
pub fn http_post(path: &str, body_json: &str, timeout: Duration, token: Option<&str>) -> Result<(u16, String), String> {
    let addr = "127.0.0.1:8000"
        .parse()
        .map_err(|e: std::net::AddrParseError| e.to_string())?;

    let mut stream = TcpStream::connect_timeout(&addr, timeout).map_err(|e| e.to_string())?;
    stream.set_read_timeout(Some(timeout)).ok();
    stream.set_write_timeout(Some(timeout)).ok();

    let auth = token.map(|token| format!("Authorization: Bearer {token}\r\n")).unwrap_or_default();
    let request = format!(
        "POST {} HTTP/1.1\r\nHost: 127.0.0.1:8000\r\nUser-Agent: Callrizer-Tauri/0.1.0\r\n{auth}Content-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
        path,
        body_json.len(),
        body_json
    );

    stream
        .write_all(request.as_bytes())
        .map_err(|e| e.to_string())?;

    let mut response = String::new();
    stream
        .read_to_string(&mut response)
        .map_err(|e| e.to_string())?;

    parse_http_response(&response)
}

/// Execute a synchronous HTTP PATCH request strictly to loopback 127.0.0.1:8000.
pub fn http_patch(path: &str, body_json: &str, timeout: Duration, token: Option<&str>) -> Result<(u16, String), String> {
    let addr = "127.0.0.1:8000"
        .parse()
        .map_err(|e: std::net::AddrParseError| e.to_string())?;

    let mut stream = TcpStream::connect_timeout(&addr, timeout).map_err(|e| e.to_string())?;
    stream.set_read_timeout(Some(timeout)).ok();
    stream.set_write_timeout(Some(timeout)).ok();

    let auth = token.map(|token| format!("Authorization: Bearer {token}\r\n")).unwrap_or_default();
    let request = format!(
        "PATCH {} HTTP/1.1\r\nHost: 127.0.0.1:8000\r\nUser-Agent: Callrizer-Tauri/0.1.0\r\n{auth}Content-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
        path,
        body_json.len(),
        body_json
    );

    stream
        .write_all(request.as_bytes())
        .map_err(|e| e.to_string())?;

    let mut response = String::new();
    stream
        .read_to_string(&mut response)
        .map_err(|e| e.to_string())?;

    parse_http_response(&response)
}

/// Execute a synchronous HTTP POST request to /system/shutdown with the privileged token.
pub fn http_post_shutdown(token: &str, timeout: Duration) -> Result<(u16, String), String> {
    let addr = "127.0.0.1:8000"
        .parse()
        .map_err(|e: std::net::AddrParseError| e.to_string())?;

    let mut stream = TcpStream::connect_timeout(&addr, timeout).map_err(|e| e.to_string())?;
    stream.set_read_timeout(Some(timeout)).ok();
    stream.set_write_timeout(Some(timeout)).ok();

    let request = format!(
        "POST /system/shutdown HTTP/1.1\r\nHost: 127.0.0.1:8000\r\nUser-Agent: Callrizer-Tauri/0.1.0\r\nX-Callrizer-Shutdown-Token: {}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
        token.trim()
    );

    stream
        .write_all(request.as_bytes())
        .map_err(|e| e.to_string())?;

    let mut response = String::new();
    stream
        .read_to_string(&mut response)
        .map_err(|e| e.to_string())?;

    parse_http_response(&response)
}

fn parse_http_response(raw: &str) -> Result<(u16, String), String> {
    let mut lines = raw.lines();
    let status_line = lines.next().ok_or("Empty HTTP response")?;
    let parts: Vec<&str> = status_line.split_whitespace().collect();
    if parts.len() < 2 {
        return Err(format!("Malformed HTTP status line: {}", status_line));
    }
    let code: u16 = parts[1]
        .parse()
        .map_err(|e: std::num::ParseIntError| e.to_string())?;

    let body = match raw.find("\r\n\r\n") {
        Some(idx) => &raw[idx + 4..],
        None => match raw.find("\n\n") {
            Some(idx) => &raw[idx + 2..],
            None => "",
        },
    };

    Ok((code, body.to_string()))
}
