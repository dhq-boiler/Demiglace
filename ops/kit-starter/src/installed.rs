use crate::Result;
use sha2::{Digest, Sha256};
use std::collections::{HashMap, HashSet};
use std::fs::{self, File};
use std::io;
use std::os::windows::fs::{MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use windows_sys::Win32::Storage::FileSystem::{
    FILE_ATTRIBUTE_REPARSE_POINT, FILE_FLAG_BACKUP_SEMANTICS, FILE_FLAG_OPEN_REPARSE_POINT,
    FILE_SHARE_READ, FILE_SHARE_WRITE,
};

// A manifest in the writable installation directory could be changed with the files.
const FILES: &str = include_str!(env!("KIT_MANIFEST"));
const UNEXPECTED: &str = "Windows Kit に配布対象外の項目があります。導入先を確認してください。";
const MISSING: &str =
    "Windows Kit のファイルが不足しています。配布版と登録情報を確認してください。";
const MISMATCH: &str = "Windows Kit の内容が配布版と一致しません。正しい版を確認してください。";
const UNREADABLE: &str =
    "Windows Kit を照合できません。使用中のファイルとアクセス権を確認してください。";

pub fn pin(path: &Path, directory: bool) -> Result<File> {
    let share = if directory {
        FILE_SHARE_READ | FILE_SHARE_WRITE
    } else {
        FILE_SHARE_READ
    };
    let file = File::options()
        .read(true)
        .share_mode(share)
        .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS)
        .open(path)
        .map_err(|_| UNREADABLE)?;
    let meta = file.metadata().map_err(|_| UNREADABLE)?;
    if meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
        return Err("Windows Kit 内のリンクは使用できません。導入先を確認してください。".into());
    }
    if (directory && !meta.is_dir()) || (!directory && !meta.is_file()) {
        return Err(MISMATCH.into());
    }
    Ok(file)
}

fn verify_contents(file: &mut File, size: u64, digest: &str) -> Result<()> {
    if file.metadata()?.len() != size {
        return Err(MISMATCH.into());
    }
    let mut hash = Sha256::new();
    if io::copy(file, &mut hash)? != size || format!("{:x}", hash.finalize()) != digest {
        return Err(MISMATCH.into());
    }
    Ok(())
}

type Pinned = Vec<(PathBuf, File)>;

pub fn verify(root: &Path, paired: bool) -> Result<Pinned> {
    verify_list(root, paired, FILES, false)
}

pub fn remove_partial(root: &Path) -> Result<()> {
    // An interrupted extraction can omit files, but may never contain a device identity or unrelated paths.
    let mut checked = verify_list(root, false, FILES, true)?;
    while checked.len() > 1 {
        let (path, handle) = checked.pop().unwrap();
        let directory = handle.metadata()?.is_dir();
        drop(handle);
        if directory {
            fs::remove_dir(path)?;
        } else {
            fs::remove_file(path)?;
        }
    }
    Ok(())
}

fn verify_list(root: &Path, paired: bool, manifest: &str, partial: bool) -> Result<Pinned> {
    let mut files = HashMap::new();
    let mut folders = HashSet::new();
    for row in manifest.lines() {
        let (digest, rest) = row.split_once(' ').ok_or(MISMATCH)?;
        let (size, name) = rest.split_once(' ').ok_or(MISMATCH)?;
        if files
            .insert(name, Some((size.parse::<u64>()?, digest)))
            .is_some()
        {
            return Err(MISMATCH.into());
        }
        let mut current = name;
        while let Some((parent, _)) = current.rsplit_once('/') {
            folders.insert(parent);
            current = parent;
        }
    }
    if files.is_empty() {
        return Err(MISMATCH.into());
    }
    // These are installed separately. The protected device record binds the address and certificate.
    for name in ["Run.exe", "server.txt", "server.pem"] {
        files.insert(name, None);
    }
    if paired {
        files.insert("device.bin", None);
    }
    let parent = root.parent().ok_or(MISSING)?;
    let mut handles = vec![
        (parent.to_owned(), pin(parent, true)?),
        (root.to_owned(), pin(root, true)?),
    ];
    let mut pending = vec![(root.to_owned(), String::new())];
    while let Some((folder, prefix)) = pending.pop() {
        for item in fs::read_dir(&folder).map_err(|_| UNREADABLE)? {
            let entry = item.map_err(|_| UNREADABLE)?;
            let name = prefix.clone() + entry.file_name().to_str().ok_or(UNEXPECTED)?;
            if folders.remove(name.as_str()) {
                handles.push((entry.path(), pin(&entry.path(), true)?));
                pending.push((entry.path(), name + "/"));
                continue;
            }
            let expected = files.remove(name.as_str()).ok_or(UNEXPECTED)?;
            let mut file = pin(&entry.path(), false)?;
            if partial {
                handles.push((entry.path(), file));
                continue;
            }
            if let Some((size, digest)) = expected {
                verify_contents(&mut file, size, digest)?;
            } else if name != "Run.exe" && file.metadata()?.len() > 64 * 1024 {
                return Err("端末登録情報のサイズが不正です。".into());
            }
            handles.push((entry.path(), file));
        }
    }
    if !partial && (!files.is_empty() || !folders.is_empty()) {
        return Err(MISSING.into());
    }
    Ok(handles)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn enrollment_and_restart_have_distinct_file_sets() -> Result<()> {
        let folder = tempfile::tempdir()?;
        let root = folder.path().join("kit");
        fs::create_dir_all(root.join("ops"))?;
        for name in ["Run.exe", "server.txt", "server.pem", "ops/run.py"] {
            fs::write(root.join(name), b"abc")?;
        }
        let list = format!("{:x} 3 ops/run.py", Sha256::digest(b"abc"));
        assert!(verify_list(&root, true, &list, false).is_err());
        verify_list(&root, false, &list, false)?;
        fs::write(root.join("device.bin"), b"identity")?;
        assert!(verify_list(&root, false, &list, false).is_err());
        let handles = verify_list(&root, true, &list, false)?;
        let path = root.join("ops/run.py");
        assert!(fs::write(&path, b"xyz").is_err());
        assert!(fs::rename(&path, root.join("old.py")).is_err());
        assert_eq!(fs::read(&path)?, b"abc");
        drop(handles);
        fs::write(&path, b"xyz")?;
        assert!(verify_list(&root, true, &list, false).is_err());
        Ok(())
    }
}
