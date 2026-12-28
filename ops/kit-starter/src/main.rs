mod installed;
mod recovery;
use sha2::{Digest, Sha256};
use std::env;
use std::fs::{self, File};
use std::io::{self, IsTerminal, Read, Write};
use std::os::windows::ffi::OsStrExt;
use std::os::windows::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use windows_sys::Win32::Storage::FileSystem::GetDiskFreeSpaceExW;

const SIZE: &str = env!("KIT_SIZE");
const DIGEST: &str = env!("KIT_DIGEST");
type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

fn send(command: &mut Command, text: &str) -> Result<()> {
    let mut child = command.stdin(Stdio::piped()).spawn()?;
    let write = child.stdin.take().unwrap().write_all(text.as_bytes());
    if !child.wait()?.success() {
        return Err("処理に失敗しました。登録コードの期限と接続先を確認してください。".into());
    }
    write?;
    Ok(())
}

fn runner(root: &Path) -> Command {
    let mut cmd = Command::new(root.join("python/python.exe"));
    cmd.current_dir(root)
        .args(["-B", "-X", "utf8", "runner/kit_start.py"]);
    cmd
}

fn check_space(available: u64, archive: u64, expanded: u64, replay: u64) -> Result<()> {
    const MIB: u64 = 1024 * 1024;
    if archive == 0 || expanded == 0 || replay == 0 {
        return Err("配布サイズが不正です。".into());
    }
    let required = archive
        .checked_add(expanded)
        .and_then(|bytes| bytes.checked_add(replay))
        .ok_or("配布サイズが不正です。")?;
    if available < required {
        return Err(format!(
            "導入先の空き容量が不足しています。必要 {} MiB、空き {} MiB。今回の登録コードは送信していません。",
            required.div_ceil(MIB),
            available / MIB
        )
        .into());
    }
    Ok(())
}

fn preflight(parent: &Path, system: &Path) -> Result<()> {
    for name in ["curl.exe", "tar.exe"] {
        if !system.join(name).is_file() {
            return Err(format!(
                "Windows 標準の {name} が見つかりません。今回の登録コードは送信していません。"
            )
            .into());
        }
    }
    let path: Vec<u16> = parent.as_os_str().encode_wide().chain([0]).collect();
    let mut free = 0;
    // ボリューム全体の空き容量ではユーザーごとのクォータを考慮できない。
    if unsafe {
        GetDiskFreeSpaceExW(
            path.as_ptr(),
            &mut free,
            std::ptr::null_mut(),
            std::ptr::null_mut(),
        )
    } == 0
    {
        return Err(io::Error::last_os_error().into());
    }
    check_space(
        free,
        SIZE.parse()?,
        env!("KIT_EXPANDED").parse()?,
        env!("KIT_REPLAY").parse()?,
    )
}

fn install(source: &Path, target: &Path, mode: Option<&str>) -> Result<()> {
    let parent = target.parent().unwrap();
    fs::create_dir_all(parent)?;
    let _parent = installed::pin(parent, true)?;
    let _guard = File::options()
        .write(true)
        .create(true)
        .truncate(false)
        .share_mode(0)
        .custom_flags(windows_sys::Win32::Storage::FileSystem::FILE_FLAG_OPEN_REPARSE_POINT)
        .open(parent.join("kit-install.lock"))
        .map_err(|e| {
            if e.raw_os_error() == Some(32) {
                io::Error::new(
                    io::ErrorKind::WouldBlock,
                    "Windows Kit の導入が既に進行中です。今回の登録コードは送信していません。",
                )
            } else {
                e
            }
        })?;
    if recovery::exists(target)? {
        return Err("登録済みです。WindowsKit 内の Run.exe を使用してください。".into());
    }
    let port: u16 = fs::read_to_string(source.join("port.txt"))?
        .trim()
        .parse()?;
    let server = format!("https://127.0.0.1:{port}");
    let cert = source.join("server.pem");
    let resume = matches!(mode, Some("--resume-install" | "--confirm-install"));
    let work = recovery::Work::open(parent, resume)?;
    if resume {
        work.verify_pairing(&server, &cert, mode == Some("--confirm-install"))?;
    } else if let Err(error) = prepare(&work, parent, &server, &cert) {
        work.discard()?;
        return Err(error);
    }
    work.commit(target)?;
    println!(
        "登録完了。次回は {} を開いてください。",
        target.join("Run.exe").display()
    );
    Ok(())
}

fn prepare(work: &recovery::Work, parent: &Path, server: &str, cert: &Path) -> Result<()> {
    let system =
        PathBuf::from(env::var_os("SystemRoot").ok_or("Windows required")?).join("System32");
    preflight(parent, &system)?;
    let zip = work.path().join("kit.zip");
    let stage = work.path().join("client");
    let code = if io::stdin().is_terminal() {
        rpassword::prompt_password("デミグラスの端末登録コードを入力してください > ")?
    } else {
        let mut line = String::new();
        io::stdin().take(80).read_to_string(&mut line)?;
        line.trim().to_owned()
    };
    let (project, secret) = code
        .split_once('.')
        .ok_or("登録コードを確認してください。")?;
    if project.len() != 36
        || !project.bytes().enumerate().all(|(i, b)| {
            if matches!(i, 8 | 13 | 18 | 23) {
                b == b'-'
            } else {
                b.is_ascii_hexdigit()
            }
        })
        || secret.len() != 32
        || !secret.bytes().all(|b| b.is_ascii_hexdigit())
    {
        return Err("登録コードを確認してください。".into());
    }
    let body = format!(r#"{{"project":"{project}","code":"{secret}"}}"#);
    println!("Windows Kit を取得しています。");
    send(
        Command::new(system.join("curl.exe"))
            .current_dir(work.path())
            .args([
                "-q",
                "--silent",
                "--show-error",
                "--fail",
                "--proto",
                "=https",
                "--noproxy",
                "*",
                "--cacert",
            ])
            .arg(cert)
            .args(["--max-time", "180", "--max-filesize", SIZE, "--output"])
            .arg(&zip)
            .args([
                "-H",
                "Content-Type: application/json",
                "--data-binary",
                "@-",
            ])
            .arg(format!("{server}/api/projects/runner/windows-kit")),
        &body,
    )?;
    let mut file = File::options().read(true).share_mode(1).open(&zip)?;
    let mut hash = Sha256::new();
    if io::copy(&mut file, &mut hash)? != SIZE.parse::<u64>()?
        || format!("{:x}", hash.finalize()) != DIGEST
    {
        return Err("Distribution mismatch".into());
    }
    fs::create_dir(&stage)?;
    if !Command::new(system.join("tar.exe"))
        .current_dir(work.path())
        .arg("-xf")
        .arg(&zip)
        .arg("-C")
        .arg(&stage)
        .status()?
        .success()
    {
        return Err("展開に失敗しました。空き容量を確認してください。".into());
    }
    drop(file);
    fs::copy(cert, stage.join("server.pem"))?;
    fs::write(stage.join("server.txt"), server)?;
    fs::copy(env::current_exe()?, stage.join("Run.exe"))?;
    let _verified = installed::verify(&stage, false)?;
    work.begin_pairing()?;
    send(runner(&stage).arg("pair"), &format!("{code}\n"))
}

fn contain_children() -> io::Result<()> {
    use windows_sys::Win32::Foundation::CloseHandle;
    use windows_sys::Win32::System::{JobObjects::*, Threading::GetCurrentProcess};
    unsafe {
        let job = CreateJobObjectW(std::ptr::null(), std::ptr::null());
        if job.is_null() {
            return Err(io::Error::last_os_error());
        }
        let mut limits: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        if SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            (&raw const limits).cast(),
            std::mem::size_of_val(&limits) as u32,
        ) == 0
            || AssignProcessToJobObject(job, GetCurrentProcess()) == 0
        {
            let error = io::Error::last_os_error();
            CloseHandle(job);
            return Err(error);
        }
        // Closing the last handle here would kill the launcher itself.
        Ok(())
    }
}

fn start() -> Result<()> {
    let exe = env::current_exe()?;
    let source = exe.parent().unwrap();
    let target = PathBuf::from(env::var_os("LOCALAPPDATA").ok_or("LOCALAPPDATA required")?)
        .join("Demiglace/WindowsKit");
    let mode = env::args().nth(1);
    let installed = source == target;
    match (installed, mode.as_deref()) {
        (_, None)
        | (false, Some("--pair-only" | "--resume-install" | "--confirm-install"))
        | (true, Some("--verify-only" | "--check" | "--once")) => (),
        _ => return Err("起動オプションと導入先を確認してください。".into()),
    }
    contain_children()?;
    if !installed {
        install(source, &target, mode.as_deref())?;
        if mode.is_some() {
            return Ok(());
        }
    }
    let _verified = installed::verify(&target, true)?;
    let mut command = runner(&target);
    match mode.as_deref() {
        Some("--verify-only") => {
            command.arg("verify");
        }
        Some("--check") => {
            command.arg("check");
        }
        Some("--once") => {
            command.arg("once");
        }
        None => (),
        _ => return Err("起動オプションを確認してください。".into()),
    }
    let result = command.status()?;
    if result.code() == Some(20) {
        if io::stdin().is_terminal() {
            eprintln!("Enter で閉じます。");
            let _ = io::stdin().read_line(&mut String::new());
        }
        std::process::exit(20);
    }
    if !result.success() {
        return Err("端末の状態を確認してください。".into());
    }
    Ok(())
}

#[test]
fn reserve_playback_space_before_download() {
    let replay: u64 = env!("KIT_REPLAY").parse().unwrap();
    let exact = replay + 300;
    assert!(check_space(exact, 100, 200, replay).is_ok());
    assert!(check_space(exact - 1, 100, 200, replay).is_err());
    assert!(check_space(u64::MAX, u64::MAX, 1, replay).is_err());
    assert!(check_space(u64::MAX, 1, 2, u64::MAX).is_err());
    assert!(check_space(u64::MAX, 1, 2, 0).is_err());
}

fn main() {
    if let Err(error) = start() {
        eprintln!("{error}");
        if io::stdin().is_terminal() {
            eprintln!("Enter で閉じます。");
            let _ = io::stdin().read_line(&mut String::new());
        }
        std::process::exit(1);
    }
}
