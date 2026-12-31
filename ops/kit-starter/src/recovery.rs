use crate::{installed, runner, Result};
use std::fs::{self, File};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::process::Stdio;

const RECEIPT: &str = concat!("Demiglace.WindowsKit.Install.v1 ", env!("KIT_DIGEST"));
const UNKNOWN: &str = "導入作業の版または内容を確認できません。作業領域を保全しました。";
const PENDING: &str = "端末登録が中断されています。同じ配布版の Start-Demiglace.exe --resume-install で配置を再開してください。";
const CONFIRM: &str = "登録の応答を確認できません。同じ配布版の Start-Demiglace.exe --confirm-install でサーバーに登録状況を照会してください。再登録は行いません。";
const ENROLLING: &str = "enrolling.bin";
const UNCERTAIN: &str =
    "登録情報を確認できません。再登録せず、管理者に端末の登録状況を確認してください。";

pub fn exists(path: &Path) -> io::Result<bool> {
    match fs::symlink_metadata(path) {
        Ok(_) => Ok(true),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(false),
        Err(e) => Err(e),
    }
}

pub struct Work {
    root: PathBuf,
    guard: File,
}

impl Work {
    pub fn open(parent: &Path, resume: bool) -> Result<Self> {
        let root = parent.join("kit-install-v1");
        if exists(&root)? {
            let guard = installed::pin(&root, true)?;
            let work = Self {
                root: root.clone(),
                guard,
            };
            let pairing = exists(&root.join("pairing"))?;
            let phase = if pairing { "pairing" } else { "release" };
            let receipt = root.join(phase);
            let pinned = installed::pin(&receipt, false)?;
            if pinned.metadata()?.len() != RECEIPT.len() as u64
                || fs::read(&receipt)? != RECEIPT.as_bytes()
            {
                return Err(UNKNOWN.into());
            }
            for item in fs::read_dir(&root)? {
                let name = item?.file_name();
                let extra = if pairing { ENROLLING } else { "kit.zip" };
                if name != phase && name != "client" && name != extra {
                    return Err(UNKNOWN.into());
                }
            }
            drop(pinned);
            if pairing {
                return if resume {
                    Ok(work)
                } else {
                    Err(work.guidance()?.into())
                };
            }
            work.discard()?;
            println!("登録前に中断した導入の一時ファイルを削除しました。");
        }
        if resume {
            return Err(
                "配置を再開できる登録情報はありません。登録コードは送信していません。".into(),
            );
        }
        fs::create_dir(&root)?;
        let guard = installed::pin(&root, true)?;
        let mut receipt = File::create_new(root.join("release"))?;
        receipt.write_all(RECEIPT.as_bytes())?;
        receipt.sync_all()?;
        Ok(Self { root, guard })
    }

    pub fn path(&self) -> &Path {
        &self.root
    }

    fn guidance(&self) -> Result<&'static str> {
        let stage = self.root.join("client");
        if !exists(&stage)? {
            return Ok(UNCERTAIN);
        }
        let _client = installed::pin(&stage, true)?;
        Ok(
            match (
                exists(&self.root.join(ENROLLING))?,
                exists(&stage.join("device.bin"))?,
            ) {
                (true, false) => CONFIRM,
                (false, true) => PENDING,
                _ => UNCERTAIN,
            },
        )
    }

    pub fn begin_pairing(&self) -> Result<()> {
        fs::remove_file(self.root.join("kit.zip"))?;
        // Once the request can reach the server, a missing response no longer means that enrollment failed.
        fs::rename(self.root.join("release"), self.root.join("pairing"))?;
        Ok(())
    }

    pub fn discard(self) -> Result<()> {
        if exists(&self.root.join("pairing"))? {
            return Err(self.guidance()?.into());
        }
        let archive = self.root.join("kit.zip");
        let zip = exists(&archive)?
            .then(|| installed::pin(&archive, false))
            .transpose()?;
        let client = self.root.join("client");
        if exists(&client)? {
            installed::remove_partial(&client)?;
        }
        if let Some(handle) = zip {
            drop(handle);
            fs::remove_file(archive)?;
        }
        self.retire("release")
    }

    pub fn verify_pairing(&self, server: &str, cert: &Path, confirm: bool) -> Result<()> {
        let stage = self.root.join("client");
        if !exists(&stage)? {
            return Err(UNCERTAIN.into());
        }
        let _client = installed::pin(&stage, true)?;
        let pending = self.root.join(ENROLLING);
        let identity = stage.join("device.bin");
        let paired = exists(&identity)?;
        if exists(&pending)? == paired {
            return Err(UNCERTAIN.into());
        }
        if confirm && paired {
            return Err(PENDING.into());
        }
        if !confirm && !paired {
            return Err(CONFIRM.into());
        }
        let _verified = installed::verify(&stage, paired)?;
        let exe = std::env::current_exe()?;
        let saved = stage.join("Run.exe");
        if fs::read(stage.join("server.txt"))? != server.as_bytes()
            || fs::metadata(cert)?.len() > 65536
            || fs::read(stage.join("server.pem"))? != fs::read(cert)?
            || fs::metadata(&saved)?.len() != fs::metadata(&exe)?.len()
            || fs::read(saved)? != fs::read(exe)?
        {
            return Err("中断時の起動ファイル、接続先または証明書が一致しません。".into());
        }
        let pinned = confirm
            .then(|| installed::pin(&pending, false))
            .transpose()?;
        if let Some(handle) = &pinned {
            if !(1..=65536).contains(&handle.metadata()?.len()) {
                return Err(UNCERTAIN.into());
            }
        }
        if !runner(&stage)
            .arg(if confirm { "confirm" } else { "verify" })
            .stdin(Stdio::null())
            .status()?
            .success()
        {
            return Err(UNCERTAIN.into());
        }
        if confirm {
            drop(pinned);
            if exists(&identity)? {
                return Err(UNKNOWN.into());
            }
            fs::rename(pending, identity)?;
        }
        Ok(())
    }

    pub fn commit(self, target: &Path) -> Result<()> {
        if exists(target)? || fs::rename(self.root.join("client"), target).is_err() {
            return Err(PENDING.into());
        }
        if self.retire("pairing").is_err() {
            eprintln!("配置済みです。導入作業の管理ファイルが残っています。");
        }
        Ok(())
    }

    fn retire(self, phase: &str) -> Result<()> {
        fs::remove_file(self.root.join(phase))?;
        drop(self.guard);
        fs::remove_dir(self.root)?;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unknown_staging_or_other_release_remains_untouched() -> Result<()> {
        let folder = tempfile::tempdir()?;
        let parent = folder.path();
        let root = parent.join("kit-install-v1");
        fs::create_dir(&root)?;
        fs::write(root.join("kit.zip"), b"keep")?;
        for phase in ["missing", "release", "pairing"] {
            if phase != "missing" {
                fs::write(root.join(phase), b"other")?;
            }
            for resume in [true, false] {
                assert!(Work::open(parent, resume).is_err());
                assert_eq!(fs::read(root.join("kit.zip"))?, b"keep");
            }
            if phase != "missing" {
                fs::remove_file(root.join(phase))?;
            }
        }
        Ok(())
    }

    #[test]
    fn incomplete_install_can_only_remove_known_unlocked_content() -> Result<()> {
        let folder = tempfile::tempdir()?;
        let parent = folder.path();
        let work = Work::open(parent, false)?;
        let root = work.path().to_path_buf();
        let stage = root.join("client");
        fs::create_dir(&stage)?;
        fs::write(stage.join("Run.exe"), b"partial")?;
        fs::write(root.join("kit.zip"), b"partial")?;
        drop(work);
        for extra in [
            stage.join("device.bin"),
            stage.join("mine"),
            root.join("mine"),
        ] {
            fs::write(&extra, b"keep")?;
            assert!(Work::open(parent, false).is_err());
            assert_eq!(fs::read(&extra)?, b"keep");
            assert!(stage.join("Run.exe").exists() && root.join("kit.zip").exists());
            fs::remove_file(extra)?;
        }
        let busy = File::options().write(true).open(stage.join("Run.exe"))?;
        assert!(Work::open(parent, false).is_err());
        assert!(root.join("kit.zip").exists());
        drop(busy);
        let fresh = Work::open(parent, false)?;
        assert!(!stage.exists() && !root.join("kit.zip").exists());
        fresh.discard()?;
        assert!(!root.exists());
        Ok(())
    }

    #[test]
    fn no_automatic_retry_when_enrollment_result_is_unknown() -> Result<()> {
        let folder = tempfile::tempdir()?;
        let parent = folder.path();
        let work = Work::open(parent, false)?;
        fs::create_dir(work.path().join("client"))?;
        fs::write(work.path().join("kit.zip"), b"test")?;
        work.begin_pairing()?;
        assert!(work.discard().is_err());
        assert!(Work::open(parent, false).is_err());
        let pending = Work::open(parent, true)?;
        assert_eq!(pending.guidance()?, UNCERTAIN);
        assert_eq!(
            pending
                .verify_pairing("", parent, false)
                .unwrap_err()
                .to_string(),
            UNCERTAIN
        );
        assert!(pending.path().join("pairing").exists());
        fs::write(pending.path().join(ENROLLING), b"pending")?;
        assert_eq!(pending.guidance()?, CONFIRM);
        fs::write(pending.path().join("client/device.bin"), b"confirmed")?;
        assert_eq!(pending.guidance()?, UNCERTAIN);
        assert!(pending.verify_pairing("", parent, true).is_err());
        fs::remove_file(pending.path().join(ENROLLING))?;
        assert_eq!(pending.guidance()?, PENDING);
        Ok(())
    }
}
