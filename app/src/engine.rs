//! The engine: prompt direction, GPT Image 2.6 calls, the image library and the SeedVR2 runner.

use base64::Engine as _;
use serde_json::{json, Value};
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

pub const KEYCHAIN_SERVICE: &str = "hyperreal-openai";
pub const EXTS: [&str; 4] = ["png", "jpg", "jpeg", "webp"];
pub const QUALITIES: [&str; 6] = ["auto", "low", "medium", "high", "xhigh", "max"];

pub type Res<T> = Result<T, String>;

// ---------- config ----------

fn env_path(var: &str, default: &str) -> PathBuf {
    std::env::var(var).map(PathBuf::from).unwrap_or_else(|_| {
        PathBuf::from(std::env::var("HOME").unwrap_or_else(|_| ".".into())).join(default)
    })
}
pub fn data_dir() -> PathBuf {
    env_path("HYPERREAL_DATA", "Hyperreal/data")
}
pub fn library_dir() -> PathBuf {
    env_path("HYPERREAL_LIBRARY", "Pictures/Hyperreal")
}
fn upscale_bin() -> PathBuf {
    data_dir().join("env/bin/mflux-upscale-seedvr2")
}
fn openai_base() -> String {
    std::env::var("OPENAI_BASE_URL")
        .unwrap_or_else(|_| "https://api.openai.com/v1".into())
        .trim_end_matches('/')
        .to_string()
}

/// The key comes from OPENAI_API_KEY or from the Keychain item `hyperreal-openai`.
pub fn openai_key() -> Option<String> {
    if let Ok(k) = std::env::var("OPENAI_API_KEY") {
        if !k.trim().is_empty() {
            return Some(k.trim().to_string());
        }
    }
    let out = Command::new("/usr/bin/security")
        .args(["find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"])
        .output()
        .ok()?;
    let key = String::from_utf8_lossy(&out.stdout).trim().to_string();
    (out.status.success() && !key.is_empty()).then_some(key)
}

pub fn storage_ready() -> (bool, String) {
    if !data_dir().exists() {
        return (false, format!("Model folder not found: {}. Is its drive connected?", data_dir().display()));
    }
    if !upscale_bin().exists() {
        return (false, "The upscaler is not installed. Run setup.sh in ~/Developer/hyperreal.".into());
    }
    if let Err(e) = std::fs::create_dir_all(library_dir()) {
        return (false, format!("Cannot write to the library folder: {e}"));
    }
    (true, "ok".into())
}

// ---------- prompt director ----------

const BASE: &str = "A real photograph, photorealistic, as captured by a camera. \
Natural, physically plausible light and shadows. \
True-to-life colour with no cinematic grading, no HDR look, no heavy retouching. \
Real surface detail: fine texture, small imperfections, natural wear. \
Correct anatomy, perspective and scale. No text, watermark, border or logo unless asked for.";

pub const LOOKS: [(&str, &str); 9] = [
    ("auto", ""),
    ("portrait", "Portrait framing, eyes sharp, 85mm lens look with shallow depth of field. Real skin: visible pores, fine hairs, slight unevenness, no smoothing or beauty filter. Soft directional window light with gentle falloff, natural catchlights in the eyes."),
    ("product", "Studio product photograph, 100mm macro lens look, the whole product in sharp focus. Large softbox key light with a soft gradient reflection, clean contact shadow on the surface. Accurate materials: brushed metal grain, glass refraction, soft plastic sheen, fabric weave."),
    ("landscape", "Wide landscape photograph, 24mm lens look, deep focus from foreground to horizon. Real atmosphere: haze with distance, natural sky gradient, believable cloud structure. Fine detail in rock, foliage and water, nothing oversaturated."),
    ("street", "Candid street photograph, 35mm lens look, handheld, natural moment. Available light only, mixed colour temperatures, real reflections on wet or worn surfaces. Slight sensor grain, imperfect framing, people unposed."),
    ("food", "Food photograph, 50mm lens look at a three-quarter angle, shallow depth of field. Soft daylight from the side, real moisture, steam, crumbs and uneven edges. Natural tableware with small marks of use."),
    ("interior", "Interior photograph, 24mm lens look with straight verticals, deep focus. Daylight through the windows mixed with warm practical lamps, soft bounce on the walls. Lived-in detail: fabric creases, wood grain, slight dust in the light."),
    ("macro", "Macro photograph at close focus, very shallow depth of field with a smooth falloff. Microscopic surface detail: fibres, droplets, scratches, pollen. Soft diffused light, no ring-flash look."),
    ("wildlife", "Wildlife photograph, 400mm telephoto lens look, subject isolated from a soft background. Sharp eye, individual fur or feather strands, natural behaviour. Early or late daylight, real habitat."),
];

pub fn direct(brief: &str, look: &str) -> Res<String> {
    let brief = brief.split_whitespace().collect::<Vec<_>>().join(" ");
    if brief.is_empty() {
        return Err("The scene is empty.".into());
    }
    let look_text = LOOKS.iter().find(|(n, _)| *n == look).map(|(_, t)| *t).unwrap_or("");
    let mut parts = vec![format!("{}.", brief.trim_end_matches('.'))];
    if !look_text.is_empty() {
        parts.push(look_text.to_string());
    }
    parts.push(BASE.to_string());
    Ok(parts.join(" "))
}

/// A WxH the API accepts: edges multiples of 16, longest edge at most 3840,
/// 655,360 to 8,294,400 pixels in total, aspect between 1:3 and 3:1.
pub fn size_for(aspect: &str, megapixels: f64) -> Res<String> {
    let bad = || format!("Bad shape '{aspect}'. Use a form like 3:2, 16:9 or 1:1.");
    let (a, b) = aspect.split_once(':').ok_or_else(bad)?;
    let (a, b): (f64, f64) = (a.trim().parse().map_err(|_| bad())?, b.trim().parse().map_err(|_| bad())?);
    if a <= 0.0 || b <= 0.0 {
        return Err(bad());
    }
    let ratio = a / b;
    if !(1.0 / 3.0..=3.0).contains(&ratio) {
        return Err("The shape must be between 1:3 and 3:1.".into());
    }
    let pixels = (megapixels * 1e6).clamp(655_360.0, 8_294_400.0);
    let h = (pixels / ratio).sqrt();
    let w = h * ratio;
    let scale = (3840.0 / w.max(h)).min(1.0);
    let (mut w, mut h) = (((w * scale) as u32) / 16 * 16, ((h * scale) as u32) / 16 * 16);
    while w * h > 8_294_400 {
        if w >= h { w -= 16 } else { h -= 16 }
    }
    while w * h < 655_360 {
        if (w as f64) <= h as f64 * ratio { w += 16 } else { h += 16 }
    }
    Ok(format!("{w}x{h}"))
}

// ---------- library ----------

pub fn valid_id(id: &str) -> bool {
    let b = id.as_bytes();
    (4..=91).contains(&b.len())
        && b[0].is_ascii_alphanumeric()
        && b.iter().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'-')
}

pub fn image_path(id: &str) -> Option<PathBuf> {
    if !valid_id(id) {
        return None;
    }
    EXTS.iter().map(|e| library_dir().join(format!("{id}.{e}"))).find(|p| p.is_file())
}

fn local_stamp(fmt: &str) -> String {
    let secs = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0) as libc::time_t;
    let mut tm: libc::tm = unsafe { std::mem::zeroed() };
    let mut buf = [0u8; 64];
    let cfmt = std::ffi::CString::new(fmt).unwrap();
    let n = unsafe {
        libc::localtime_r(&secs, &mut tm);
        libc::strftime(buf.as_mut_ptr() as *mut libc::c_char, buf.len(), cfmt.as_ptr(), &tm)
    };
    String::from_utf8_lossy(&buf[..n]).into_owned()
}

pub fn new_id(label: &str) -> String {
    let mut slug = String::new();
    for c in label.to_lowercase().chars() {
        if c.is_ascii_alphanumeric() {
            slug.push(c);
        } else if !slug.ends_with('-') && !slug.is_empty() {
            slug.push('-');
        }
        if slug.len() >= 40 {
            break;
        }
    }
    let slug = slug.trim_matches('-');
    let base = format!("{}-{}", local_stamp("%Y%m%d-%H%M%S"), if slug.is_empty() { "image" } else { slug });
    let mut candidate = base.clone();
    let mut n = 1;
    while image_path(&candidate).is_some() {
        n += 1;
        candidate = format!("{base}-{n}");
    }
    candidate
}

pub fn save_meta(id: &str, mut meta: Value) -> Res<Value> {
    let path = image_path(id).ok_or("The image file is missing.")?;
    let (w, h) = image::image_dimensions(&path).map_err(|e| format!("That file is not a readable image: {e}"))?;
    meta["width"] = json!(w);
    meta["height"] = json!(h);
    meta["bytes"] = json!(std::fs::metadata(&path).map(|m| m.len()).unwrap_or(0));
    meta["file"] = json!(path.to_string_lossy());
    meta["id"] = json!(id);
    if meta.get("created").is_none() {
        meta["created"] = json!(local_stamp("%Y-%m-%dT%H:%M:%S"));
    }
    let text = serde_json::to_string_pretty(&meta).map_err(|e| e.to_string())?;
    std::fs::write(library_dir().join(format!("{id}.json")), text).map_err(|e| e.to_string())?;
    Ok(meta)
}

pub fn get(id: &str) -> Option<Value> {
    if !valid_id(id) {
        return None;
    }
    if let Ok(text) = std::fs::read_to_string(library_dir().join(format!("{id}.json"))) {
        if let Ok(v) = serde_json::from_str::<Value>(&text) {
            return Some(v);
        }
    }
    image_path(id)?;
    save_meta(id, json!({"kind": "import"})).ok()
}

pub fn list_images(limit: usize) -> Vec<Value> {
    let mut items: Vec<Value> = std::fs::read_dir(library_dir())
        .into_iter()
        .flatten()
        .flatten()
        .filter_map(|e| {
            let p = e.path();
            let ext = p.extension()?.to_str()?.to_lowercase();
            let stem = p.file_stem()?.to_str()?.to_string();
            (EXTS.contains(&ext.as_str()) && valid_id(&stem)).then(|| get(&stem)).flatten()
        })
        .collect();
    items.sort_by(|a, b| b["created"].as_str().unwrap_or("").cmp(a["created"].as_str().unwrap_or("")));
    items.truncate(limit);
    items
}

pub fn thumbnail(id: &str, edge: u32) -> Option<PathBuf> {
    let src = image_path(id)?;
    let cache = library_dir().join(".thumbs");
    std::fs::create_dir_all(&cache).ok()?;
    let out = cache.join(format!("{id}-{edge}.jpg"));
    let fresh = match (std::fs::metadata(&out), std::fs::metadata(&src)) {
        (Ok(o), Ok(s)) => o.modified().ok() >= s.modified().ok(),
        _ => false,
    };
    if !fresh {
        let img = image::open(&src).ok()?.thumbnail(edge, edge).to_rgb8();
        let mut file = std::fs::File::create(&out).ok()?;
        image::codecs::jpeg::JpegEncoder::new_with_quality(&mut file, 86).encode_image(&img).ok()?;
    }
    Some(out)
}

// ---------- GPT Image 2.6 ----------

fn model_id(model: &str) -> Res<&'static str> {
    match model {
        "sunburst" | "gpt-image-2.6-sunburst" => Ok("gpt-image-2.6-sunburst"),
        "flare" | "gpt-image-2.6-flare" => Ok("gpt-image-2.6-flare"),
        _ => Err(format!("Unknown model '{model}'. Use sunburst or flare.")),
    }
}

fn agent() -> ureq::Agent {
    ureq::Agent::config_builder()
        .timeout_global(Some(Duration::from_secs(600)))
        .http_status_as_error(false)
        .build()
        .into()
}

fn need_key() -> Res<String> {
    openai_key().ok_or_else(|| format!("No OpenAI API key found. Add a Keychain item named '{KEYCHAIN_SERVICE}'."))
}

fn read_reply(mut resp: ureq::http::Response<ureq::Body>) -> Res<Value> {
    let status = resp.status().as_u16();
    let mut text = String::new();
    resp.body_mut()
        .with_config()
        .limit(400 * 1024 * 1024)
        .reader()
        .read_to_string(&mut text)
        .map_err(|e| format!("Could not read OpenAI's reply: {e}"))?;
    let v: Value = serde_json::from_str(&text).unwrap_or(Value::Null);
    if status >= 400 {
        let msg = v["error"]["message"].as_str().map(str::to_string).unwrap_or_else(|| text.chars().take(500).collect());
        return Err(format!("OpenAI returned {status}: {msg}"));
    }
    Ok(v)
}

fn store(data: &Value, label: &str, meta: Value, started: Instant) -> Res<Vec<Value>> {
    std::fs::create_dir_all(library_dir()).map_err(|e| e.to_string())?;
    let mut out = Vec::new();
    for item in data["data"].as_array().into_iter().flatten() {
        let Some(b64) = item["b64_json"].as_str() else { continue };
        let bytes = base64::engine::general_purpose::STANDARD.decode(b64).map_err(|e| format!("Bad image data: {e}"))?;
        let id = new_id(label);
        std::fs::write(library_dir().join(format!("{id}.png")), bytes).map_err(|e| e.to_string())?;
        let mut m = meta.clone();
        m["seconds"] = json!((started.elapsed().as_secs_f64() * 10.0).round() / 10.0);
        m["usage"] = data["usage"].clone();
        out.push(save_meta(&id, m)?);
    }
    if out.is_empty() {
        return Err("OpenAI returned no image data.".into());
    }
    Ok(out)
}

pub struct GenOpts<'a> {
    pub brief: &'a str,
    pub model: &'a str,
    pub quality: &'a str,
    pub aspect: &'a str,
    pub megapixels: f64,
    pub look: &'a str,
    pub raw_prompt: bool,
}

pub fn generate(o: &GenOpts) -> Res<Value> {
    if !QUALITIES.contains(&o.quality) {
        return Err(format!("Unknown quality '{}'.", o.quality));
    }
    let key = need_key()?;
    let prompt = if o.raw_prompt { o.brief.trim().to_string() } else { direct(o.brief, o.look)? };
    let size = size_for(o.aspect, o.megapixels)?;
    let model = model_id(o.model)?;
    let body = json!({"model": model, "prompt": prompt, "size": size, "quality": o.quality, "output_format": "png", "n": 1});
    let started = Instant::now();
    let resp = agent()
        .post(&format!("{}/images/generations", openai_base()))
        .header("Authorization", &format!("Bearer {key}"))
        .send_json(&body)
        .map_err(|e| format!("Could not reach OpenAI: {e}"))?;
    let data = read_reply(resp)?;
    let meta = json!({"kind": "generated", "brief": o.brief, "prompt": prompt, "model": model,
        "quality": o.quality, "aspect": o.aspect, "look": o.look, "requested_size": size});
    Ok(store(&data, o.brief, meta, started)?.remove(0))
}

pub fn edit(image: &str, instruction: &str, model: &str, quality: &str) -> Res<Value> {
    let key = need_key()?;
    let path = image_path(image).ok_or("No such image.")?;
    let model = model_id(model)?;
    let bytes = std::fs::read(&path).map_err(|e| e.to_string())?;
    let name = path.file_name().and_then(|n| n.to_str()).unwrap_or("image.png");
    let mime = match path.extension().and_then(|e| e.to_str()) {
        Some("jpg") | Some("jpeg") => "image/jpeg",
        Some("webp") => "image/webp",
        _ => "image/png",
    };
    let boundary = format!("hyperreal{:x}", SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(7));
    let mut body: Vec<u8> = Vec::with_capacity(bytes.len() + 2048);
    for (k, v) in [("model", model), ("prompt", instruction.trim()), ("quality", quality), ("size", "auto"), ("output_format", "png")] {
        body.extend(format!("--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n").as_bytes());
    }
    body.extend(format!("--{boundary}\r\nContent-Disposition: form-data; name=\"image[]\"; filename=\"{name}\"\r\nContent-Type: {mime}\r\n\r\n").as_bytes());
    body.extend(&bytes);
    body.extend(format!("\r\n--{boundary}--\r\n").as_bytes());
    let started = Instant::now();
    let resp = agent()
        .post(&format!("{}/images/edits", openai_base()))
        .header("Authorization", &format!("Bearer {key}"))
        .header("Content-Type", &format!("multipart/form-data; boundary={boundary}"))
        .send(&body[..])
        .map_err(|e| format!("Could not reach OpenAI: {e}"))?;
    let data = read_reply(resp)?;
    let meta = json!({"kind": "edited", "brief": instruction, "prompt": instruction, "model": model,
        "quality": quality, "parents": [image]});
    Ok(store(&data, instruction, meta, started)?.remove(0))
}

// ---------- SeedVR2 ----------

fn parse_scale(scale: &str) -> Res<String> {
    let s = scale.trim().to_lowercase();
    if let Some(f) = s.strip_suffix('x') {
        let f: f64 = f.parse().map_err(|_| "Bad scale.".to_string())?;
        if !(f > 1.0 && f <= 8.0) {
            return Err("Scale must be above 1x and at most 8x.".into());
        }
        return Ok(format!("{f}x"));
    }
    let edge: u32 = s.parse().map_err(|_| "Bad scale.".to_string())?;
    if !(256..=8192).contains(&edge) {
        return Err("A pixel target is the shortest edge, between 256 and 8192.".into());
    }
    Ok(edge.to_string())
}

/// Runs one upscale in its own process. A file lock shared with the MCP server
/// keeps it to one at a time, so a 16 GB Mac does not run out of memory.
pub fn upscale(image: &str, scale: &str, softness: f64, mut on_log: impl FnMut(&str)) -> Res<Value> {
    let (ok, why) = storage_ready();
    if !ok {
        return Err(why);
    }
    let src = image_path(image).ok_or("No such image.")?;
    let resolution = parse_scale(scale)?;
    let (w, h) = image::image_dimensions(&src).map_err(|e| e.to_string())?;
    let factor = match resolution.strip_suffix('x') {
        Some(f) => f.parse::<f64>().unwrap_or(2.0),
        None => resolution.parse::<f64>().unwrap_or(1024.0) / w.min(h) as f64,
    };
    let low_ram = (w as f64 * h as f64 * factor * factor) > 12_000_000.0;
    let seed = (SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.subsec_nanos()).unwrap_or(1) % 2_000_000_000).max(1);
    let model = std::env::var("HYPERREAL_UPSCALE_MODEL").unwrap_or_else(|_| "seedvr2-3b".into());
    // Prefer the saved 8-bit copy: smaller to load, same output in testing (7.7 GB peak, 2026-12-01).
    let saved = data_dir().join("models").join(format!("{model}-q8"));
    let model_args: Vec<std::ffi::OsString> = if saved.is_dir() {
        vec!["--model".into(), saved.into_os_string(), "--base-model".into(), model.clone().into()]
    } else {
        vec!["--model".into(), model.clone().into()]
    };
    let label = format!("{}-up{}", image.get(16..).filter(|s| !s.is_empty()).unwrap_or(image), resolution);
    let id = new_id(&label);
    let out = library_dir().join(format!("{id}.png"));

    let lock = std::fs::File::create(data_dir().join("upscale.lock")).map_err(|e| e.to_string())?;
    on_log("Waiting for the upscaler");
    unsafe { libc::flock(std::os::fd::AsRawFd::as_raw_fd(&lock), libc::LOCK_EX) };

    let started = Instant::now();
    let mut cmd = Command::new("/bin/sh");
    cmd.arg("-c").arg("exec \"$0\" \"$@\" 2>&1").arg(upscale_bin())
        .args(&model_args).arg("--image-path").arg(&src)
        .args(["--resolution", &resolution, "--seed", &seed.to_string(), "--softness", &format!("{}", softness.clamp(0.0, 1.0)), "--output"]).arg(&out)
        // Always the low-memory path: a full-memory run reset this 16 GB Mac once.
        .args(["--low-ram", "--vae-tile-size", "256", "--mlx-cache-limit-gb", "2"])
        .env("HF_HOME", data_dir().join("hf"))
        .env("PYTHONUNBUFFERED", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::piped());
    let mut child = cmd.spawn().map_err(|e| format!("Could not start the upscaler: {e}"))?;
    let mut tail: Vec<String> = Vec::new();
    if let Some(mut pipe) = child.stdout.take() {
        let (mut buf, mut line) = ([0u8; 4096], Vec::<u8>::new());
        while let Ok(n) = pipe.read(&mut buf) {
            if n == 0 {
                break;
            }
            for &b in &buf[..n] {
                if b == b'\n' || b == b'\r' {
                    let text = String::from_utf8_lossy(&line).trim().to_string();
                    if !text.is_empty() {
                        on_log(&text);
                        tail.push(text);
                        if tail.len() > 14 {
                            tail.remove(0);
                        }
                    }
                    line.clear();
                } else {
                    line.push(b);
                }
            }
        }
    }
    let status = child.wait().map_err(|e| e.to_string())?;
    drop(lock);
    if !status.success() || !out.is_file() {
        return Err(format!("SeedVR2 failed.\n{}", tail.join("\n")));
    }
    let brief = get(image).and_then(|m| m["brief"].as_str().map(str::to_string));
    save_meta(&id, json!({"kind": "upscaled", "parent": image, "upscale_model": model, "scale": resolution,
        "softness": softness, "seed": seed, "low_ram": low_ram, "source_size": [w, h], "brief": brief,
        "seconds": (started.elapsed().as_secs_f64() * 10.0).round() / 10.0}))
}

pub fn import(name: &str, bytes: &[u8]) -> Res<Value> {
    let ext = Path::new(name).extension().and_then(|e| e.to_str()).unwrap_or("").to_lowercase();
    if !EXTS.contains(&ext.as_str()) {
        return Err("Use a PNG, JPEG or WebP file.".into());
    }
    if bytes.len() > 80 * 1024 * 1024 {
        return Err("That file is over 80 MB.".into());
    }
    std::fs::create_dir_all(library_dir()).map_err(|e| e.to_string())?;
    let stem = Path::new(name).file_stem().and_then(|s| s.to_str()).unwrap_or("image");
    let id = new_id(stem);
    let path = library_dir().join(format!("{id}.{ext}"));
    std::fs::write(&path, bytes).map_err(|e| e.to_string())?;
    save_meta(&id, json!({"kind": "import", "brief": name})).inspect_err(|_| {
        let _ = std::fs::remove_file(&path);
    })
}
