#![cfg_attr(
    all(not(debug_assertions), not(feature = "rehearsal")),
    windows_subsystem = "windows"
)]

mod helper;
use reqwest::{Client, RequestBuilder};
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::{
    sync::{
        atomic::{AtomicBool, Ordering},
        Mutex,
    },
    time::Duration,
};
use tauri::{ipc::Channel, Manager, State};
use tokio::sync::oneshot;

type Result<T> = std::result::Result<T, &'static str>;
const OFFLINE: &str = "EDITH lost its local service. The temporary trial ended. Reopen EDITH.";

#[derive(Clone, Deserialize)]
struct Connection {
    url: String,
    event: String,
    token: String,
}

fn valid(value: &str) -> bool {
    (1..=90).contains(&value.len())
        && value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
}

impl Connection {
    fn local(&self) -> bool {
        self.url
            .strip_prefix("http://127.0.0.1:")
            .and_then(|p| p.parse::<u16>().ok())
            .is_some_and(|p| p > 0)
            && valid(&self.event)
            && !self.token.is_empty()
    }
}

struct Desk {
    client: Client,
    venue: bool,
    personal: bool,
    connection: Mutex<Option<Connection>>,
    opening: tokio::sync::Mutex<()>,
    helper: Mutex<Option<helper::Helper>>,
    stream: Mutex<Option<(String, oneshot::Sender<()>)>>,
    started: AtomicBool,
}

impl Desk {
    fn connection(&self) -> Result<Connection> {
        if self
            .helper
            .lock()
            .unwrap()
            .as_mut()
            .is_some_and(|p| !p.alive())
        {
            return Err(OFFLINE);
        }
        self.connection.lock().unwrap().clone().ok_or(OFFLINE)
    }
    fn stop(&self) {
        self.stream.lock().unwrap().take();
        self.helper.lock().unwrap().take();
    }
}

#[derive(Deserialize)]
#[serde(tag = "mode", rename_all = "lowercase", deny_unknown_fields)]
enum Launch {
    Demo,
    Usb {
        model: Option<std::path::PathBuf>,
    },
    Venue {
        event: String,
        token: String,
        port: u16,
    },
}

async fn start_local(
    desk: &Desk,
    sample: bool,
    model: Option<std::path::PathBuf>,
) -> Result<Connection> {
    let (helper, connection) =
        tauri::async_runtime::spawn_blocking(move || helper::start(sample, model))
            .await
            .map_err(|_| OFFLINE)??;
    *desk.helper.lock().unwrap() = Some(helper);
    Ok(connection)
}

// Existing private launchers still pass credentials through a one-use pipe.
// An ordinary desktop launch waits for the user before touching any devices.
#[tauri::command]
async fn connect(desk: State<'_, Desk>) -> Result<Option<bool>> {
    let _lock = desk.opening.lock().await;
    if desk.connection.lock().unwrap().is_some() {
        return Ok(Some(desk.personal));
    }
    let connection = if desk.venue {
        tauri::async_runtime::spawn_blocking(|| {
            use std::io::Read;
            let invalid = "Start the venue window from an authorised local event.";
            let input = std::io::stdin().lock().take(4096);
            let connection: Connection = serde_json::from_reader(input).map_err(|_| invalid)?;
            if !connection.local() {
                return Err(invalid);
            }
            Ok(connection)
        })
        .await
        .map_err(|_| OFFLINE)??
    } else if cfg!(feature = "rehearsal") {
        start_local(&desk, false, None).await?
    } else {
        return Ok(None);
    };
    *desk.connection.lock().unwrap() = Some(connection);
    Ok(Some(desk.personal))
}

#[derive(Deserialize)]
struct StageEvent {
    event: String,
}

async fn venue_connection(
    client: &Client,
    mut event: String,
    token: String,
    port: u16,
) -> Result<Connection> {
    if port == 0 || token.len() > 512 || !token.starts_with("eop_") {
        return Err("Use the operator token for this event and a valid local port.");
    }
    let url = format!("http://127.0.0.1:{port}");
    let get = |path: &str| {
        client
            .get(format!("{url}/venue/v1/{path}"))
            .bearer_auth(&token)
            .timeout(Duration::from_secs(5))
    };
    let offline = "Start the venue service on this PC or check the port in Advanced.";
    let auto = event.is_empty();
    if auto {
        let reply = get("stage/connection").send().await.map_err(|_| offline)?;
        match reply.status().as_u16() {
            200 => {
                event = reply
                    .json::<StageEvent>()
                    .await
                    .map_err(|_| "Check the local venue service.")?
                    .event;
            }
            401 | 403 => return Err("Check the operator token for this event."),
            404 => return Err("Enter the event ID in Advanced to connect manually."),
            _ => return Err(offline),
        }
    }
    if !valid(&event) {
        return Err("Check the event ID in Advanced.");
    }
    // Automatic resolution already authenticated this operator. The dashboard
    // fetches the fleet on mount. Avoid a redundant copy of the full roster.
    if !auto {
        let reply = get(&format!("events/{event}/fleet"))
            .send()
            .await
            .map_err(|_| offline)?;
        if !reply.status().is_success() {
            return Err("Check the event ID and operator token.");
        }
        reply.bytes().await.map_err(|_| offline)?;
    }
    Ok(Connection { url, event, token })
}

#[tauri::command]
async fn open_desk(desk: State<'_, Desk>, launch: Launch) -> Result<()> {
    let _lock = desk.opening.lock().await;
    if desk.venue || desk.connection.lock().unwrap().is_some() {
        return Err("Close the current desk first.");
    }
    let connection = match launch {
        Launch::Demo => start_local(&desk, true, None).await?,
        Launch::Usb { model } => start_local(&desk, false, model).await?,
        Launch::Venue { event, token, port } => {
            venue_connection(&desk.client, event, token, port).await?
        }
    };
    *desk.connection.lock().unwrap() = Some(connection);
    Ok(())
}

#[tauri::command]
async fn leave_desk(desk: State<'_, Desk>) -> Result<bool> {
    let _lock = desk.opening.lock().await;
    if desk.venue || (desk.started.load(Ordering::Acquire) && !helper::confirm()) {
        return Ok(false);
    }
    desk.connection.lock().unwrap().take();
    desk.started.store(false, Ordering::Release);
    desk.stream.lock().unwrap().take();
    let helper = desk.helper.lock().unwrap().take();
    tauri::async_runtime::spawn_blocking(move || drop(helper))
        .await
        .map_err(|_| OFFLINE)?;
    Ok(true)
}

#[derive(Serialize)]
struct Reply {
    status: u16,
    body: String,
}

async fn send(req: RequestBuilder, connection: Connection) -> Result<Reply> {
    let response = req
        .bearer_auth(&connection.token)
        .timeout(Duration::from_secs(9))
        .send()
        .await
        .map_err(|_| OFFLINE)?;
    let status = response.status().as_u16();
    let body = if response.status().is_success() {
        response.text().await.map_err(|_| OFFLINE)?
    } else {
        String::new()
    };
    Ok(Reply { status, body })
}

#[tauri::command]
async fn fleet(desk: State<'_, Desk>) -> Result<Reply> {
    let Ok(c) = desk.connection() else {
        return Ok(Reply {
            status: 410,
            body: String::new(),
        });
    };
    send(
        desk.client
            .get(format!("{}/venue/v1/events/{}/fleet", c.url, c.event)),
        c,
    )
    .await
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Edit {
    control: String,
    included: bool,
    name: Option<String>,
}

#[tauri::command]
async fn finish_private(app: tauri::AppHandle, desk: State<'_, Desk>) -> Result<()> {
    if !desk.personal {
        return Err("Private window required");
    }
    app.exit(0);
    Ok(())
}

#[tauri::command]
async fn memory(
    app: tauri::AppHandle,
    desk: State<'_, Desk>,
    body: serde_json::Value,
) -> Result<Reply> {
    if !desk.personal {
        return Err("Private window required");
    }
    let c = desk.connection()?;
    let mut reply = send(
        desk.client
            .post(format!("{}/venue/v1/events/{}/memory", c.url, c.event))
            .json(&body),
        c,
    )
    .await?;
    if reply.status == 200 && body["action"] == "export" {
        let error = "Couldn't save the files. Check your Downloads folder.";
        let output: serde_json::Value = serde_json::from_str(&reply.body).map_err(|_| error)?;
        let folder = app.path().download_dir().map_err(|_| error)?;
        let id = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map_err(|_| error)?
            .as_millis();
        let name = format!("EDITH-{id}");
        let target = folder.join(&name);
        std::fs::create_dir(&target).map_err(|_| error)?;
        let csv = output["csv"].as_str().ok_or(error)?;
        std::fs::write(target.join("follow-ups.csv"), format!("\u{feff}{csv}"))
            .map_err(|_| error)?;
        std::fs::write(target.join("handbook.json"), output["handbook"].to_string())
            .map_err(|_| error)?;
        reply.body = json!({"folder": name}).to_string();
    }
    Ok(reply)
}

#[tauri::command]
async fn stage(desk: State<'_, Desk>, body: serde_json::Value) -> Result<Reply> {
    let c = desk.connection()?;
    send(
        desk.client
            .post(format!("{}/venue/v1/events/{}/stage", c.url, c.event))
            .json(&body),
        c,
    )
    .await
}

#[tauri::command]
async fn change(desk: State<'_, Desk>, edit: Edit) -> Result<Reply> {
    let c = desk.connection()?;
    if !valid(&edit.control) {
        return Err("Invalid badge");
    }
    let mut body = json!({"included": edit.included});
    if let Some(name) = edit.name {
        if !edit.control.starts_with("usb-")
            || name.chars().count() > 48
            || name.chars().any(char::is_control)
        {
            return Err("Invalid display name");
        }
        body["name"] = json!(name);
    }
    send(
        desk.client
            .put(format!(
                "{}/venue/v1/events/{}/fleet/{}",
                c.url, c.event, edit.control
            ))
            .json(&body),
        c,
    )
    .await
}

#[tauri::command]
async fn start(desk: State<'_, Desk>, room: String, operation: String) -> Result<Reply> {
    let c = desk.connection()?;
    if !valid(&room) || !valid(&operation) {
        return Err("Invalid room or operation");
    }
    let body = json!({"operation":operation,"room":room,"window_seconds":60,"upload_grace_seconds":45,"instant":true});
    let reply = send(
        desk.client
            .post(format!("{}/voice/v1/events/{}/sessions", c.url, c.event))
            .json(&body),
        c,
    )
    .await?;
    if (200..300).contains(&reply.status) && desk.helper.lock().unwrap().is_some() {
        desk.started.store(true, Ordering::Release);
    }
    Ok(reply)
}

#[tauri::command]
fn unsubscribe(desk: State<'_, Desk>, key: String) {
    let mut slot = desk.stream.lock().unwrap();
    if slot.as_ref().is_some_and(|(id, _)| id == &key) {
        slot.take();
    }
}

// One subscription per window. Replacing it drops the old cancellation sender.
// Split on bytes first, as a UTF-8 character can straddle HTTP chunks.
#[tauri::command]
async fn subscribe(
    desk: State<'_, Desk>,
    id: String,
    key: String,
    channel: Channel<serde_json::Value>,
) -> Result<u16> {
    let c = desk.connection()?;
    if !valid(&id) || !valid(&key) {
        return Err("Invalid subscription");
    }
    let (tx, mut cancel) = oneshot::channel();
    *desk.stream.lock().unwrap() = Some((key, tx));
    let req = desk
        .client
        .get(format!(
            "{}/voice/v1/sessions/{}/live?view=board&compact=true",
            c.url, id
        ))
        .bearer_auth(&c.token);
    let mut response = tokio::select! {
        _ = &mut cancel => return Err("Cancelled"),
        r = req.send() => r.map_err(|_| OFFLINE)?,
    };
    let status = response.status().as_u16();
    if response.status().is_success() {
        tauri::async_runtime::spawn(async move {
            let mut pending = Vec::new();
            'feed: loop {
                let chunk = tokio::select! {
                    _ = &mut cancel => return,
                    r = response.chunk() => match r {Ok(Some(bytes)) => bytes, _ => break},
                };
                pending.extend_from_slice(&chunk);
                if pending.len() > 8 * 1024 * 1024 {
                    break;
                }
                let mut consumed = 0;
                while let Some(pos) = pending[consumed..].iter().position(|b| *b == b'\n') {
                    let Ok(line) = std::str::from_utf8(&pending[consumed..consumed + pos]) else {
                        break 'feed;
                    };
                    if channel.send(json!({"line":line})).is_err() {
                        return;
                    }
                    consumed += pos + 1;
                }
                pending.drain(..consumed);
            }
            let _ = channel.send(json!({"end":true}));
        });
    }
    Ok(status)
}

#[cfg(feature = "rehearsal")]
#[tauri::command]
fn benchmark(app: tauri::AppHandle, report: serde_json::Value) {
    println!("REPORT {}", report);
    app.exit(0);
}

fn main() {
    let mode = std::env::args_os().nth(1);
    let personal = mode.as_ref().is_some_and(|s| s == "--personal");
    let venue = personal || mode.is_some_and(|s| s == "--venue");
    #[cfg(not(feature = "rehearsal"))]
    let Some(_guard) = helper::instance(venue, personal).expect("EDITH instance lock") else {
        return;
    };
    let client = Client::builder()
        .redirect(reqwest::redirect::Policy::none())
        .no_proxy()
        .connect_timeout(Duration::from_secs(4))
        .read_timeout(Duration::from_secs(12))
        .build()
        .unwrap();
    let builder = tauri::Builder::default().manage(Desk {
        client,
        venue,
        personal,
        connection: Mutex::new(None),
        opening: tokio::sync::Mutex::new(()),
        helper: Mutex::new(None),
        stream: Mutex::new(None),
        started: AtomicBool::new(false),
    });
    #[cfg(feature = "rehearsal")]
    let builder = builder.on_page_load(|window, payload| {
        if payload.event() == tauri::webview::PageLoadEvent::Finished {
            window.eval(concat!("window.finishBenchmark=report=>window.__TAURI_INTERNALS__.invoke('benchmark',{report});\n",
            include_str!("../../pilot/bench/board.js"))).unwrap();
        }
    }).invoke_handler(tauri::generate_handler![connect,open_desk,leave_desk,fleet,stage,memory,finish_private,change,start,subscribe,unsubscribe,benchmark]);
    #[cfg(not(feature = "rehearsal"))]
    let builder = builder
        .setup(move |app| {
            let main = app.get_webview_window("main").unwrap();
            if personal {
                main.set_title("EDITH Personal")?;
            } else if venue {
                main.set_title("EDITH Venue")?;
            }
            main.show()?;
            Ok(())
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                let desk = window.state::<Desk>();
                if !desk.venue && desk.started.load(Ordering::Acquire) && !helper::confirm() {
                    api.prevent_close();
                }
            }
        })
        .invoke_handler(tauri::generate_handler![
            connect,
            open_desk,
            leave_desk,
            fleet,
            stage,
            memory,
            finish_private,
            change,
            start,
            subscribe,
            unsubscribe
        ]);
    builder
        .build(tauri::generate_context!())
        .expect("EDITH failed to start")
        .run(|app, event| {
            if let tauri::RunEvent::Exit = event {
                app.state::<Desk>().stop();
            }
        });
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn operator_connection_checks_inputs_before_sending() {
        tauri::async_runtime::block_on(async {
            let client = Client::new();
            for (event, token, port, expected) in [
                ("", "admin", 8781, "Use the operator token"),
                ("", "eop_example", 0, "Use the operator token"),
                ("../other", "eop_example", 8781, "Check the event ID"),
            ] {
                let result = venue_connection(&client, event.into(), token.into(), port).await;
                assert!(result.err().unwrap().starts_with(expected));
            }
        });
    }

    #[test]
    fn local_endpoint_and_identifiers() {
        for bad in [
            "",
            "../events",
            "Q&A",
            "user/room",
            "?token=1",
            &"a".repeat(91),
        ] {
            assert!(!valid(bad));
        }
        assert!(valid("usb-ABC_1"));
        let mut c = Connection {
            url: "http://127.0.0.1:34567".into(),
            event: "one-badge".into(),
            token: "test".into(),
        };
        assert!(c.local());
        c.url.push_str("@other.invalid");
        assert!(!c.local());
    }
}
