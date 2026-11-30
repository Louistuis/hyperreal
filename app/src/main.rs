//! Hyperreal: a native Mac window over a local engine.
//! `Hyperreal` opens the app. `Hyperreal --headless` runs only the local server (for testing).

mod engine;

use serde_json::{json, Value};
use std::collections::HashMap;
use std::io::Read;
use std::sync::{Arc, Mutex};
use std::time::{SystemTime, UNIX_EPOCH};
use tiny_http::{Header, Method, Request, Response, Server};

const INDEX_HTML: &str = include_str!("../../web/index.html");
const PORT: u16 = 8792;

type Jobs = Arc<Mutex<HashMap<String, Value>>>;

fn now() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs_f64()).unwrap_or(0.0)
}

fn set(jobs: &Jobs, id: &str, f: impl FnOnce(&mut Value)) {
    if let Some(j) = jobs.lock().unwrap().get_mut(id) {
        f(j);
    }
}

/// Pulls "42%" out of a progress line.
fn percent(line: &str) -> Option<u64> {
    let i = line.find('%')?;
    let digits: String = line[..i].chars().rev().take_while(|c| c.is_ascii_digit()).collect::<String>().chars().rev().collect();
    digits.parse().ok().filter(|p| *p <= 100)
}

fn start_job(jobs: &Jobs, kind: &str, label: &str, work: impl FnOnce(&dyn Fn(&str), &dyn Fn(&str)) -> engine::Res<Value> + Send + 'static) -> Value {
    let id = format!("{:x}", (now() * 1e6) as u128);
    let job = json!({"id": id, "kind": kind, "label": label.chars().take(120).collect::<String>(), "state": "running",
        "stage": "Starting", "log": "", "percent": null, "result": null, "error": null, "started": now()});
    {
        let mut map = jobs.lock().unwrap();
        if map.len() > 60 {
            let mut old: Vec<(String, f64)> = map.iter().map(|(k, v)| (k.clone(), v["started"].as_f64().unwrap_or(0.0))).collect();
            old.sort_by(|a, b| a.1.total_cmp(&b.1));
            for (k, _) in old.into_iter().take(20) {
                map.remove(&k);
            }
        }
        map.insert(id.clone(), job.clone());
    }
    let jobs = jobs.clone();
    std::thread::spawn(move || {
        let stage = |s: &str| set(&jobs, &id, |j| { j["stage"] = json!(s); j["percent"] = Value::Null; });
        let log = |l: &str| set(&jobs, &id, |j| {
            j["log"] = json!(l.chars().rev().take(160).collect::<String>().chars().rev().collect::<String>());
            if let Some(p) = percent(l) { j["percent"] = json!(p); }
        });
        let result = work(&stage, &log);
        set(&jobs, &id, |j| match result {
            Ok(v) => { j["state"] = json!("done"); j["result"] = v; }
            Err(e) => { j["state"] = json!("failed"); j["error"] = json!(e.chars().take(900).collect::<String>()); }
        });
    });
    job
}

fn header(k: &str, v: &str) -> Header {
    Header::from_bytes(k.as_bytes(), v.as_bytes()).unwrap()
}

fn send_json(req: Request, status: u16, v: &Value) {
    let _ = req.respond(Response::from_string(v.to_string()).with_status_code(status)
        .with_header(header("Content-Type", "application/json")).with_header(header("Cache-Control", "no-store")));
}

fn fail(req: Request, status: u16, msg: &str) {
    send_json(req, status, &json!({"detail": msg}));
}

fn send_file(req: Request, path: &std::path::Path) {
    let mime = match path.extension().and_then(|e| e.to_str()) {
        Some("png") => "image/png",
        Some("webp") => "image/webp",
        _ => "image/jpeg",
    };
    match std::fs::File::open(path) {
        Ok(f) => { let _ = req.respond(Response::from_file(f).with_header(header("Content-Type", mime)).with_header(header("Cache-Control", "private, max-age=3600"))); }
        Err(_) => fail(req, 404, "Not found."),
    }
}

fn body_bytes(req: &mut Request, limit: u64) -> Option<Vec<u8>> {
    let mut buf = Vec::new();
    req.as_reader().take(limit + 1).read_to_end(&mut buf).ok()?;
    (buf.len() as u64 <= limit).then_some(buf)
}

/// Decodes %XX escapes from the X-Filename header.
fn unescape(text: &str) -> String {
    let b = text.as_bytes();
    let (mut out, mut i) = (Vec::with_capacity(b.len()), 0);
    while i < b.len() {
        let hex = (b[i] == b'%' && i + 2 < b.len())
            .then(|| std::str::from_utf8(&b[i + 1..i + 3]).ok().and_then(|h| u8::from_str_radix(h, 16).ok()))
            .flatten();
        match hex {
            Some(v) => { out.push(v); i += 3; }
            None => { out.push(b[i]); i += 1; }
        }
    }
    String::from_utf8_lossy(&out).into_owned()
}

fn s<'a>(v: &'a Value, k: &str, default: &'a str) -> &'a str {
    v[k].as_str().unwrap_or(default)
}

fn handle(mut req: Request, jobs: &Jobs) {
    // Only this Mac may talk to the engine, and only pages it served itself.
    let host_ok = req.headers().iter().any(|h| h.field.equiv("Host") && {
        let v = h.value.as_str();
        v.starts_with("127.0.0.1:") || v.starts_with("localhost:")
    });
    let origin_ok = req.headers().iter().filter(|h| h.field.equiv("Origin")).all(|h| {
        let v = h.value.as_str();
        v.starts_with("http://127.0.0.1:") || v.starts_with("http://localhost:")
    });
    if !host_ok || !origin_ok {
        return fail(req, 403, "Forbidden.");
    }
    let url = req.url().to_string();
    let (path, query) = url.split_once('?').unwrap_or((&url, ""));
    let post = *req.method() == Method::Post;

    if post {
        let name = req.headers().iter().find(|h| h.field.equiv("X-Filename")).map(|h| h.value.as_str().to_string());
        let Some(bytes) = body_bytes(&mut req, 90 * 1024 * 1024) else { return fail(req, 413, "That is too large.") };
        if path == "/api/import" {
            let name = unescape(name.as_deref().unwrap_or("image.png"));
            return match engine::import(&name, &bytes) {
                Ok(v) => send_json(req, 200, &v),
                Err(e) => fail(req, 400, &e),
            };
        }
        let b: Value = serde_json::from_slice(&bytes).unwrap_or(Value::Null);
        let brief = s(&b, "brief", "").trim().to_string();
        let (look, model, quality, aspect) = (s(&b, "look", "auto").to_string(), s(&b, "model", "sunburst").to_string(),
            s(&b, "quality", "high").to_string(), s(&b, "aspect", "3:2").to_string());
        let mp = b["megapixels"].as_f64().unwrap_or(2.4).clamp(0.6, 8.3);
        let raw = b["raw_prompt"].as_bool().unwrap_or(false);
        let softness = b["softness"].as_f64().unwrap_or(0.0).clamp(0.0, 1.0);
        match path {
            "/api/preview-prompt" => {
                let prompt = if raw { Ok(brief.clone()) } else { engine::direct(&brief, &look) };
                match (prompt, engine::size_for(&aspect, mp)) {
                    (Ok(p), Ok(size)) => send_json(req, 200, &json!({"prompt": p, "size": size})),
                    (Err(e), _) | (_, Err(e)) => fail(req, 400, &e),
                }
            }
            "/api/make" => {
                if brief.is_empty() || brief.len() > 8000 { return fail(req, 400, "Write a scene first."); }
                if engine::openai_key().is_none() { return fail(req, 400, "No OpenAI API key found. See the key note in the app."); }
                let up = s(&b, "upscale", "2x").to_string();
                let job = start_job(jobs, "make", &brief.clone(), move |stage, log| {
                    stage("Generating");
                    let generated = engine::generate(&engine::GenOpts { brief: &brief, model: &model, quality: &quality,
                        aspect: &aspect, megapixels: mp, look: &look, raw_prompt: raw })?;
                    let mut upscaled = Value::Null;
                    if !matches!(up.as_str(), "none" | "off" | "1x" | "") {
                        stage("Upscaling");
                        upscaled = engine::upscale(generated["id"].as_str().unwrap_or(""), &up, softness, log)?;
                    }
                    Ok(json!({"generated": generated, "upscaled": upscaled}))
                });
                send_json(req, 200, &job)
            }
            "/api/upscale" => {
                let image = s(&b, "image", "").to_string();
                if engine::image_path(&image).is_none() { return fail(req, 404, "No such image."); }
                let scale = s(&b, "scale", "2x").to_string();
                let job = start_job(jobs, "upscale", &format!("Upscale {scale}"), move |stage, log| {
                    stage("Upscaling");
                    Ok(json!({"upscaled": engine::upscale(&image, &scale, softness, log)?}))
                });
                send_json(req, 200, &job)
            }
            "/api/edit" => {
                let image = s(&b, "image", "").to_string();
                let instruction = s(&b, "instruction", "").trim().to_string();
                if engine::image_path(&image).is_none() { return fail(req, 404, "No such image."); }
                if instruction.is_empty() { return fail(req, 400, "Say what to change."); }
                if engine::openai_key().is_none() { return fail(req, 400, "No OpenAI API key found. See the key note in the app."); }
                let job = start_job(jobs, "edit", &instruction.clone(), move |stage, _| {
                    stage("Editing");
                    Ok(json!({"generated": engine::edit(&image, &instruction, &model, &quality)?}))
                });
                send_json(req, 200, &job)
            }
            "/api/reveal" => match engine::image_path(s(&b, "image", "")) {
                Some(p) => {
                    let _ = std::process::Command::new("/usr/bin/open").arg(if b["open"].as_bool().unwrap_or(false) { "--" } else { "-R" }).arg(p).spawn();
                    send_json(req, 200, &json!({"ok": true}))
                }
                None => fail(req, 404, "No such image."),
            },
            _ => fail(req, 404, "Not found."),
        }
        return;
    }

    match path {
        "/" => { let _ = req.respond(Response::from_string(INDEX_HTML).with_header(header("Content-Type", "text/html; charset=utf-8")).with_header(header("Cache-Control", "no-store"))); }
        "/api/status" => {
            let (ok, note) = engine::storage_ready();
            send_json(req, 200, &json!({"key": engine::openai_key().is_some(), "storage": ok, "note": note,
                "library": engine::library_dir().to_string_lossy(), "looks": engine::LOOKS.iter().map(|l| l.0).collect::<Vec<_>>(),
                "keychain_service": engine::KEYCHAIN_SERVICE, "native": true}))
        }
        "/api/library" => send_json(req, 200, &json!(engine::list_images(300))),
        "/api/jobs" => {
            let mut list: Vec<Value> = jobs.lock().unwrap().values().cloned().collect();
            list.sort_by(|a, b| b["started"].as_f64().unwrap_or(0.0).total_cmp(&a["started"].as_f64().unwrap_or(0.0)));
            list.truncate(12);
            send_json(req, 200, &json!(list))
        }
        p if p.starts_with("/img/") => match engine::image_path(&p[5..]) {
            Some(f) => send_file(req, &f),
            None => fail(req, 404, "Not found."),
        },
        p if p.starts_with("/thumb/") => {
            let edge = if query.contains("edge=1600") { 1600 } else { 640 };
            match engine::thumbnail(&p[7..], edge) {
                Some(f) => send_file(req, &f),
                None => fail(req, 404, "Not found."),
            }
        }
        _ => fail(req, 404, "Not found."),
    }
}

fn serve() -> u16 {
    let server = Server::http(("127.0.0.1", PORT)).or_else(|_| Server::http(("127.0.0.1", 0))).expect("could not open a local port");
    let port = server.server_addr().to_ip().map(|a| a.port()).unwrap_or(PORT);
    let server = Arc::new(server);
    let jobs: Jobs = Arc::new(Mutex::new(HashMap::new()));
    for _ in 0..6 {
        let (server, jobs) = (server.clone(), jobs.clone());
        std::thread::spawn(move || {
            while let Ok(req) = server.recv() {
                handle(req, &jobs);
            }
        });
    }
    port
}

fn main() {
    let port = serve();
    if std::env::args().any(|a| a == "--headless") {
        println!("http://127.0.0.1:{port}");
        loop {
            std::thread::park();
        }
    }

    use muda::{Menu, PredefinedMenuItem, Submenu};
    use tao::dpi::LogicalSize;
    use tao::event::{Event, WindowEvent};
    use tao::event_loop::{ControlFlow, EventLoop};
    use tao::window::WindowBuilder;

    let event_loop = EventLoop::new();
    let window = WindowBuilder::new()
        .with_title("Hyperreal")
        .with_inner_size(LogicalSize::new(1320.0, 880.0))
        .with_min_inner_size(LogicalSize::new(760.0, 560.0))
        .build(&event_loop)
        .expect("could not open the window");

    // Without an Edit menu, copy and paste do not work in the text fields.
    let menu = Menu::new();
    let app_menu = Submenu::new("Hyperreal", true);
    let _ = app_menu.append_items(&[&PredefinedMenuItem::about(None, None), &PredefinedMenuItem::separator(),
        &PredefinedMenuItem::hide(None), &PredefinedMenuItem::hide_others(None), &PredefinedMenuItem::separator(), &PredefinedMenuItem::quit(None)]);
    let edit = Submenu::new("Edit", true);
    let _ = edit.append_items(&[&PredefinedMenuItem::undo(None), &PredefinedMenuItem::redo(None), &PredefinedMenuItem::separator(),
        &PredefinedMenuItem::cut(None), &PredefinedMenuItem::copy(None), &PredefinedMenuItem::paste(None), &PredefinedMenuItem::select_all(None)]);
    let win_menu = Submenu::new("Window", true);
    let _ = win_menu.append_items(&[&PredefinedMenuItem::minimize(None), &PredefinedMenuItem::fullscreen(None), &PredefinedMenuItem::close_window(None)]);
    let _ = menu.append_items(&[&app_menu, &edit, &win_menu]);
    menu.init_for_nsapp();

    let _webview = wry::WebViewBuilder::new()
        .with_url(format!("http://127.0.0.1:{port}/"))
        .with_background_color((11, 11, 12, 255))
        .build(&window)
        .expect("could not create the web view");

    event_loop.run(move |event, _, flow| {
        *flow = ControlFlow::Wait;
        if let Event::WindowEvent { event: WindowEvent::CloseRequested, .. } = event {
            *flow = ControlFlow::Exit;
        }
    });
}
