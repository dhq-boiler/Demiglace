mod job;
use sha2::{Digest, Sha256};
use std::env;
use std::fs::{self, File};
use std::io::{self, Read, Write};
use std::os::windows::fs::{MetadataExt, OpenOptionsExt};
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};
use windows_sys::Win32::Storage::FileSystem::{
    GetDiskFreeSpaceExW, FILE_ATTRIBUTE_REPARSE_POINT, FILE_FLAG_OPEN_REPARSE_POINT,
    FILE_SHARE_READ,
};

// The input stream cannot specify a filename, length, command or digest.
const INDEX: &str = include_str!(env!("GUEST_INDEX"));
type Result<T> = std::result::Result<T, &'static str>;

fn valid_attempt(id: &str) -> bool {
    id.len() == 36
        && id != "00000000-0000-0000-0000-000000000000"
        && id.bytes().enumerate().all(|(i, c)| match i {
            8 | 13 | 18 | 23 => c == b'-',
            _ => c.is_ascii_digit() || (b'a'..=b'f').contains(&c),
        })
}

fn open_readonly(path: &Path) -> Result<File> {
    let file = File::options()
        .read(true)
        .share_mode(FILE_SHARE_READ)
        .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT)
        .open(path)
        .map_err(|_| "open")?;
    let meta = file.metadata().map_err(|_| "metadata")?;
    if !meta.is_file() || meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
        return Err("file-type");
    }
    Ok(file)
}

fn unpack(root: &Path, mut data: File) -> Result<Vec<File>> {
    use std::os::windows::ffi::OsStrExt;
    let path: Vec<u16> = root.as_os_str().encode_wide().chain([0]).collect();
    let mut free = 0;
    let total: u64 = env!("GUEST_SIZE").parse().map_err(|_| "index")?;
    if data.metadata().map_err(|_| "metadata")?.len() != total {
        return Err("size");
    }
    if unsafe {
        GetDiskFreeSpaceExW(
            path.as_ptr(),
            &mut free,
            std::ptr::null_mut(),
            std::ptr::null_mut(),
        )
    } == 0
        || free < total + 32 * 1024 * 1024
    {
        return Err("space");
    }
    let mut pinned = Vec::new();
    for row in INDEX.lines() {
        let mut columns = row.splitn(3, ' ');
        let expected = columns.next().ok_or("index")?;
        let size: u64 = columns
            .next()
            .ok_or("index")?
            .parse()
            .map_err(|_| "index")?;
        let target = root.join(columns.next().ok_or("index")?);
        fs::create_dir_all(target.parent().ok_or("index")?).map_err(|_| "folder")?;
        let mut file = File::create_new(&target).map_err(|_| "create")?;
        if io::copy(&mut (&mut data).take(size), &mut file).map_err(|_| "write")? != size {
            return Err("truncated");
        }
        drop(file);
        let mut checked = open_readonly(&target)?;
        let mut hash = Sha256::new();
        if io::copy(&mut checked, &mut hash).map_err(|_| "verify")? != size
            || format!("{:x}", hash.finalize()) != expected
        {
            return Err("digest");
        }
        pinned.push(checked);
    }
    if data.read(&mut [0]).map_err(|_| "read")? != 0 {
        return Err("trailing");
    }
    Ok(pinned)
}

fn render(root: &Path, id: &str, variant: &str) -> Result<Vec<u8>> {
    let subject = root.join("subject");
    let runtime = root.join("dotnet");
    let system = env::var_os("SystemRoot").ok_or("system")?;
    let mut trial = File::create_new(subject.join("trial.txt")).map_err(|_| "trial")?;
    writeln!(trial, "{id}\n{variant}").map_err(|_| "trial")?;
    drop(trial);
    let _trial = open_readonly(&subject.join("trial.txt"))?;
    let stop = env::temp_dir().join(format!("dg-stop-{id}"));
    if stop.try_exists().map_err(|_| "stop")? {
        return Err("cancelled");
    }
    let mut child = Command::new(runtime.join("dotnet.exe"))
        .current_dir(&subject)
        .arg(subject.join("Fixture.dll"))
        .arg("--check-layout")
        .env_clear()
        .env("SystemRoot", &system)
        .env("WINDIR", &system)
        .env("PATH", Path::new(&system).join("System32"))
        .env("TEMP", root)
        .env("TMP", root)
        .env("DOTNET_ROOT", &runtime)
        .env("DOTNET_ROOT_X64", &runtime)
        .env("DOTNET_MULTILEVEL_LOOKUP", "0")
        .env("DOTNET_CLI_TELEMETRY_OPTOUT", "1")
        .env("DOTNET_EnableDiagnostics", "0")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|_| "start")?;
    let until = Instant::now() + Duration::from_secs(15);
    loop {
        let stopping = stop.try_exists().unwrap_or(true);
        match child.try_wait() {
            Ok(Some(status)) if status.success() => break,
            Ok(Some(_)) => return Err("render"),
            Ok(None) if !stopping && Instant::now() < until => {
                std::thread::sleep(Duration::from_millis(30))
            }
            _ => {
                let _ = child.kill();
                child.wait().map_err(|_| "stop")?;
                return Err(if stopping { "cancelled" } else { "timeout" });
            }
        }
    }

    let mut reply = Vec::new();
    let mut append = |name: &str, max: u64| -> Result<()> {
        let mut data = Vec::new();
        open_readonly(&subject.join(name))?
            .take(max + 1)
            .read_to_end(&mut data)
            .map_err(|_| "output")?;
        if data.is_empty() || data.len() as u64 > max {
            return Err("length");
        }
        reply.extend((data.len() as u32).to_le_bytes());
        reply.extend(data);
        Ok(())
    };
    let name = id.replace('-', "");
    append("layout.json", 2048)?;
    append(&format!("{name}.txt"), 256)?;
    if variant == "Original" {
        append(&format!("{name}.trace.json"), 1024)?;
    } else if subject
        .join(format!("{name}.trace.json"))
        .try_exists()
        .map_err(|_| "trace")?
    {
        return Err("trace");
    }
    for i in 0..13 {
        append(&format!("frame{i:02}.png"), 128 * 1024)?;
    }
    reply.extend(Sha256::digest(&reply));
    Ok(reply)
}

fn run() -> Result<()> {
    let args: Vec<_> = env::args_os().skip(1).collect();
    let [id, variant] = args.as_slice() else {
        return Err("arguments");
    };
    let id = id.to_str().filter(|i| valid_attempt(i)).ok_or("attempt")?;
    let variant = variant
        .to_str()
        .filter(|v| matches!(*v, "Original" | "Fixed"))
        .ok_or("variant")?;
    job::contain_children().map_err(|_| "job")?;
    let data = open_readonly(
        &env::current_exe()
            .map_err(|_| "location")?
            .with_file_name("runtime.bin"),
    )?;
    let work = tempfile::Builder::new()
        .prefix("dg-guest-")
        .tempdir()
        .map_err(|_| "scratch")?;
    let result = unpack(work.path(), data).and_then(|_files| render(work.path(), id, variant));
    // Partial output is not evidence that the trial was removed.
    work.close().map_err(|_| "cleanup")?;
    io::stdout()
        .lock()
        .write_all(&result?)
        .map_err(|_| "response")
}

fn main() {
    if let Err(code) = run() {
        eprintln!("guest:{code}");
        std::process::exit(1);
    }
}
