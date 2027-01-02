use crate::Connection;
use std::{
    io::{BufRead, BufReader, Write},
    mem::size_of,
    os::windows::{io::AsRawHandle, process::CommandExt},
    process::{Child, Command, Stdio},
    sync::mpsc,
    thread,
    time::Duration,
};
use windows_sys::Win32::{
    Foundation::{CloseHandle, GetLastError, ERROR_ALREADY_EXISTS, HANDLE},
    System::{
        JobObjects::*,
        Threading::{CreateMutexW, CREATE_NO_WINDOW},
    },
    UI::WindowsAndMessaging::*,
};

struct OwnedHandle(HANDLE);
// A kernel handle is process-wide and only closed by its single owner.
unsafe impl Send for OwnedHandle {}
impl Drop for OwnedHandle {
    fn drop(&mut self) {
        unsafe {
            CloseHandle(self.0);
        }
    }
}

pub struct Instance {
    _guard: OwnedHandle,
}

pub fn instance(venue: bool, personal: bool) -> Result<Option<Instance>, &'static str> {
    let name = wide(if personal {
        r"Local\EDITH.PersonalDesk"
    } else if venue {
        r"Local\EDITH.VenueDesk"
    } else {
        r"Local\EDITH.UsbDesk"
    });
    let title = wide(if venue { "EDITH Venue" } else { "EDITH Q&A" });
    unsafe {
        let handle = CreateMutexW(std::ptr::null(), 0, name.as_ptr());
        if handle.is_null() {
            return Err("Could not reserve the USB desk.");
        }
        let guard = OwnedHandle(handle);
        if GetLastError() == ERROR_ALREADY_EXISTS {
            if personal {
                return Ok(None);
            }
            let mut window = std::ptr::null_mut();
            loop {
                window = FindWindowExW(
                    std::ptr::null_mut(),
                    window,
                    std::ptr::null(),
                    title.as_ptr(),
                );
                if window.is_null() {
                    break;
                }
                if IsWindowVisible(window) != 0 {
                    if IsIconic(window) != 0 {
                        ShowWindow(window, SW_RESTORE);
                    }
                    SetForegroundWindow(window);
                    break;
                }
            }
            return Ok(None);
        }
        Ok(Some(Instance { _guard: guard }))
    }
}

fn wide(text: &str) -> Vec<u16> {
    text.encode_utf16().chain(Some(0)).collect()
}

pub fn confirm() -> bool {
    unsafe {
        MessageBoxW(
            std::ptr::null_mut(),
            wide("End this USB trial? Its recordings and questions will be cleared.").as_ptr(),
            wide("EDITH Q&A").as_ptr(),
            MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2,
        ) == IDYES
    }
}

pub struct Helper {
    child: Child,
    _job: OwnedHandle,
}

impl Drop for Helper {
    fn drop(&mut self) {
        drop(self.child.stdin.take());
        for _ in 0..50 {
            if matches!(self.child.try_wait(), Ok(Some(_))) {
                return;
            }
            thread::sleep(Duration::from_millis(50));
        }
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

#[cfg(feature = "rehearsal")]
fn command(_demo: bool, _model: Option<std::path::PathBuf>) -> Result<Command, &'static str> {
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap();
    let mut cmd = Command::new(root.join("pilot/.venv/Scripts/python.exe"));
    cmd.current_dir(root)
        .args(["-B", "-m", "pilot.bench.sidecar"]);
    Ok(cmd)
}

#[cfg(not(feature = "rehearsal"))]
fn command(demo: bool, model: Option<std::path::PathBuf>) -> Result<Command, &'static str> {
    use std::path::PathBuf;
    #[derive(serde::Deserialize)]
    struct Settings {
        model: PathBuf,
        device: String,
        cuda_bin: Option<PathBuf>,
        known_badge: Option<[String; 2]>,
    }
    let runtime = std::env::current_exe()
        .map_err(|_| "Missing application folder.")?
        .parent()
        .unwrap()
        .join("runtime");
    let mut cmd = Command::new(runtime.join("python.exe"));
    cmd.current_dir(&runtime)
        .env("HF_HUB_OFFLINE", "1")
        .env_remove("EDITH_VENUE_TOKEN")
        .env_remove("EDITH_VENUE_SECRET")
        .env_remove("LUMA_API_KEY");
    for (k, _) in std::env::vars_os() {
        if k.to_string_lossy()
            .to_ascii_uppercase()
            .starts_with("EDITH_STAGE_")
        {
            cmd.env_remove(k);
        }
    }
    if demo {
        cmd.args(["-I", "-B", "-m", "pilot.sample_desk"]);
        return Ok(cmd);
    }
    let settings = if let Some(model) = model {
        Settings {
            model,
            device: "cpu".into(),
            cuda_bin: None,
            known_badge: None,
        }
    } else {
        let home = PathBuf::from(std::env::var_os("LOCALAPPDATA").ok_or("Missing local profile.")?)
            .join("EDITH");
        let config = std::fs::read(home.join("desktop.json"))
            .map_err(|_| "Enter your local Faster-Whisper model folder to start USB mode.")?;
        serde_json::from_slice(&config).map_err(|_| "Check the EDITH model settings.")?
    };
    if !settings.model.is_absolute()
        || ["model.bin", "config.json", "tokenizer.json"]
            .iter()
            .any(|file| !settings.model.join(file).is_file())
    {
        return Err(
            "Choose a local Faster-Whisper folder with model.bin, config.json and tokenizer.json.",
        );
    }
    cmd.args(["-I", "-B", "-m", "pilot.sidecar", "--model"])
        .arg(settings.model)
        .arg("--device")
        .arg(&settings.device);
    if let Some([id, name]) = settings.known_badge {
        cmd.arg("--known-badge").arg(id).arg(name);
    }
    if settings.device == "cuda" {
        if let Some(bin) = settings.cuda_bin {
            if !bin.is_absolute() || !bin.join("cublas64_12.dll").is_file() {
                return Err("Could not find the configured CUDA libraries.");
            }
            let path = std::env::var_os("PATH").unwrap_or_default();
            let paths = std::iter::once(bin).chain(std::env::split_paths(&path));
            cmd.env(
                "PATH",
                std::env::join_paths(paths).map_err(|_| "Check the CUDA folder.")?,
            );
        }
    }
    Ok(cmd)
}

pub fn start(
    demo: bool,
    model: Option<std::path::PathBuf>,
) -> Result<(Helper, Connection), &'static str> {
    let fail = "The local service did not start. Check the EDITH installation.";
    let mut cmd = command(demo, model)?;
    let job = unsafe {
        let raw = CreateJobObjectW(std::ptr::null(), std::ptr::null());
        if raw.is_null() {
            return Err(fail);
        }
        let guard = OwnedHandle(raw);
        let mut limits: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        if SetInformationJobObject(
            raw,
            JobObjectExtendedLimitInformation,
            (&limits as *const JOBOBJECT_EXTENDED_LIMIT_INFORMATION).cast(),
            size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
        ) == 0
        {
            return Err(fail);
        }
        guard
    };
    let child = cmd
        .creation_flags(CREATE_NO_WINDOW)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|_| fail)?;
    let mut helper = Helper { child, _job: job };
    // Python waits for this handshake before opening a port or loading Whisper.
    if unsafe { AssignProcessToJobObject(helper._job.0, helper.child.as_raw_handle()) } == 0 {
        return Err(fail);
    }
    helper
        .child
        .stdin
        .as_mut()
        .unwrap()
        .write_all(b"start\n")
        .map_err(|_| fail)?;
    let pipe = helper.child.stdout.take().unwrap();
    let (tx, rx) = mpsc::channel();
    thread::spawn(move || {
        let mut lines = BufReader::new(pipe).lines();
        let first = lines
            .next()
            .and_then(Result::ok)
            .and_then(|s| serde_json::from_str::<Connection>(&s).ok());
        let _ = tx.send(first);
        for line in lines {
            if line.is_err() {
                break;
            }
        }
    });
    let connection = rx
        .recv_timeout(Duration::from_secs(30))
        .map_err(|_| fail)?
        .ok_or(fail)?;
    if !connection.local() {
        return Err(fail);
    }
    Ok((helper, connection))
}

impl Helper {
    pub fn alive(&mut self) -> bool {
        matches!(self.child.try_wait(), Ok(None))
    }
}
