//! Granica jadra dla procesu perimetru (T4, #6).
//!
//! `tools.rs` waliduje sciezki w aplikacji — to higiena wejscia, nie sandbox.
//! Ten modul naklada Landlock na **wlasny proces**: workspace jest jedynym
//! drzewem, do ktorego wolno czytac i pisac; reszta systemu (`~`, `/etc`,
//! `/proc`) jest poza zasiegiem nawet dla kodu, ktory nie przeszedl walidacji.
//!
//! Landlock jest nieuprzywilejowany, nieodwracalny i dziedziczony przez dzieci,
//! wiec wystarczy jedna warstwa nalozona na starcie `ardntai mcp` — przed
//! pierwszym wywolaniem narzedzia.
//!
//! ABI czytamy przez `landlock_create_ruleset(NULL, 0, VERSION)` (kernel
//! userspace API). Na jadrze bez Landlock zwracamy [`Error::Unsupported`],
//! a nie panike: probe konczy sie kodem 77, `mcp` odmawia startu glosnym
//! bledem zamiast udawac sandbox.

use landlock::{
    path_beneath_rules, Access, AccessFs, Ruleset, RulesetAttr, RulesetCreatedAttr, RulesetStatus,
    ABI,
};
use std::fmt;
use std::path::{Path, PathBuf};

/// Probe: sciezka dozwolona przez reguly.
pub const EXIT_ALLOWED: i32 = 0;
/// Probe: jadro odmowilo dostepu (`EACCES`).
pub const EXIT_DENIED: i32 = 3;
/// Probe: plik nie istnieje (`ENOENT`) — to nie jest odmowa sandboxa.
pub const EXIT_NOT_FOUND: i32 = 4;
/// Probe: inny blad wejscia/wyjscia (np. `ENOTDIR`) albo nieudany test zapisu.
pub const EXIT_IO_ERROR: i32 = 5;
/// Probe / `mcp`: jadro nie wspiera Landlock (albo ma go wylaczonego).
pub const EXIT_UNSUPPORTED: i32 = 77;
/// `mcp` / probe: workspace jest katalogiem systemowym albo domowym (blad uzycia).
pub const EXIT_BAD_WORKSPACE: i32 = 2;

const LANDLOCK_CREATE_RULESET_VERSION: libc::c_uint = 1;
/// Ostatni ABI znany crate'owi `landlock` 0.4.4. Nowsze jadra (tu: 8) obsluguja
/// ten zestaw praw; roznica ABI 7/8 dotyczy praw, ktorych perimetr nie uzywa.
const CRATE_MAX_ABI: ABI = ABI::V6;

/// Drzewa systemowe, ktorych nie wolno podac jako workspace — ani one same,
/// ani ich podkatalogi: `-w /etc/ssl` albo `-w /usr/lib` to nadal system,
/// nie projekt. `/` obslugujemy osobno (dokladnie), bo `starts_with("/")`
/// pasowaloby do kazdej sciezki.
const SYSTEM_DIRS: [&str; 11] = [
    "/etc", "/usr", "/bin", "/sbin", "/lib", "/lib64", "/proc", "/dev", "/sys", "/var", "/boot",
];

#[derive(Debug)]
pub enum Error {
    /// Jadro nie ma Landlocka albo ma go wylaczonego (ENOSYS/EOPNOTSUPP/EINVAL).
    Unsupported(String),
    /// Landlock jest, ale nie udalo sie go nalozyc albo nie jest w pelni wymuszony.
    Failed(String),
    /// Workspace jest zbyt szeroki, zeby cokolwiek znaczyl (np. `/`, `$HOME`).
    Workspace(String),
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Error::Unsupported(why) => write!(f, "Landlock niedostepny: {}", why),
            Error::Failed(why) => write!(f, "Landlock nie nalozony: {}", why),
            Error::Workspace(why) => write!(f, "niedozwolony workspace: {}", why),
        }
    }
}

impl std::error::Error for Error {}

/// Wynik nalozenia reguly — dowod, ze proces jest juz ograniczony.
#[derive(Debug, Clone)]
pub struct Restriction {
    /// ABI jadra odczytane przed nalozeniem reguly.
    pub abi: i32,
    /// Zkanonizowany workspace, ktory zostal jedynym drzewem rw.
    pub workspace: PathBuf,
}

/// ABI Landlocka wspierane przez jadro. `Ok(0)` nie wystepuje: brak wsparcia
/// to [`Error::Unsupported`].
pub fn kernel_abi() -> Result<i32, Error> {
    // SAFETY: syscall czyta tylko argumenty; przy zapytaniu o wersje przekazujemy
    // NULL/0, wiec jadro nie zapisuje do pamieci procesu.
    let ret = unsafe {
        libc::syscall(
            libc::SYS_landlock_create_ruleset,
            std::ptr::null::<libc::c_void>(),
            0usize,
            LANDLOCK_CREATE_RULESET_VERSION,
        )
    };
    if ret < 0 {
        let err = std::io::Error::last_os_error();
        let why = match err.raw_os_error() {
            Some(libc::ENOSYS) => "syscall landlock_create_ruleset nie istnieje".to_string(),
            Some(libc::EOPNOTSUPP) => "Landlock wylaczony w jadrze (EOPNOTSUPP)".to_string(),
            Some(libc::EINVAL) => "jadro nie zna flagi LANDLOCK_CREATE_RULESET_VERSION".to_string(),
            _ => format!("landlock_create_ruleset(VERSION): {}", err),
        };
        return Err(Error::Unsupported(why));
    }
    Ok(ret as i32)
}

fn crate_abi(abi: i32) -> ABI {
    match abi {
        n if n <= 0 => ABI::Unsupported,
        1 => ABI::V1,
        2 => ABI::V2,
        3 => ABI::V3,
        4 => ABI::V4,
        5 => ABI::V5,
        _ => CRATE_MAX_ABI,
    }
}

/// `$HOME` w formie kanonicznej, jesli da sie go odczytac.
fn home_dir() -> Option<PathBuf> {
    let home = PathBuf::from(std::env::var_os("HOME")?);
    Some(std::fs::canonicalize(&home).unwrap_or(home))
}

/// Odrzuca workspace, na ktorym sandbox nie znaczylby nic: katalog systemowy,
/// katalog domowy albo jego przodek (np. `/home`). Sprawdzamy po kanonizacji,
/// zeby `-w $HOME/..` nie omijalo reguly.
fn validate_workspace(workspace: &Path) -> Result<(), Error> {
    if workspace == Path::new("/")
        || SYSTEM_DIRS
            .iter()
            .any(|dir| workspace.starts_with(Path::new(dir)))
    {
        return Err(Error::Workspace(format!(
            "{} jest katalogiem systemowym (albo jego podkatalogiem); wybierz katalog projektu",
            workspace.display()
        )));
    }
    if let Some(home) = home_dir() {
        if workspace == home {
            return Err(Error::Workspace(format!(
                "{} jest katalogiem domowym (~); wybierz katalog projektu",
                workspace.display()
            )));
        }
        if home.starts_with(workspace) {
            return Err(Error::Workspace(format!(
                "{} jest nadrzedny nad katalogiem domowym ({}); wybierz katalog projektu",
                workspace.display(),
                home.display()
            )));
        }
    }
    Ok(())
}

/// Nakłada Landlock na biezacy proces: `workspace` rw, wszystko inne odciete.
///
/// Wywoluj raz, po sparsowaniu argumentow, a przed pierwsza operacja na
/// plikach. Regula jest nieodwracalna — nie da sie jej zdjac w tym procesie.
pub fn restrict(workspace: &Path) -> Result<Restriction, Error> {
    // Regula dziala na hierarchii, wiec sciezka musi byc kanoniczna: inaczej
    // wpis przez symlink wskazywalby inne drzewo niz to, ktore widzi jadro.
    let workspace = std::fs::canonicalize(workspace)
        .map_err(|e| Error::Failed(format!("workspace {}: {}", workspace.display(), e)))?;
    validate_workspace(&workspace)?;
    let abi = kernel_abi()?;
    let access = AccessFs::from_all(crate_abi(abi));

    // Best-effort jest tu celowe: jadro z ABI < 6 nie zna czesci praw
    // (np. IOCTL_DEV), ale brak tych praw nie oslabia granicy plikowej.
    // Po nalozeniu sprawdzamy status i kazde czesciowe wymuszenie jest
    // bledem — sandbox ma byc albo pelny, albo go nie ma.
    let status = Ruleset::default()
        .handle_access(access)
        .map_err(|e| Error::Failed(format!("handle_access: {}", e)))?
        .create()
        .map_err(|e| Error::Failed(format!("create: {}", e)))?
        .add_rules(path_beneath_rules([&workspace], access))
        .map_err(|e| Error::Failed(format!("add_rules {}: {}", workspace.display(), e)))?
        .restrict_self()
        .map_err(|e| Error::Failed(format!("restrict_self: {}", e)))?;

    if status.ruleset != RulesetStatus::FullyEnforced {
        return Err(Error::Failed(format!(
            "status {:?} (no_new_privs={})",
            status.ruleset, status.no_new_privs
        )));
    }
    if !status.no_new_privs {
        return Err(Error::Failed(
            "PR_SET_NO_NEW_PRIVS nie zostal ustawiony".to_string(),
        ));
    }

    Ok(Restriction { abi, workspace })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn kernel_abi_is_reported_or_explicitly_unsupported() {
        match kernel_abi() {
            Ok(abi) => assert!(abi >= 1, "ABI musi byc dodatnie, bylo {}", abi),
            Err(Error::Unsupported(_)) => {}
            Err(e) => panic!("nieoczekiwany blad detekcji ABI: {}", e),
        }
    }

    #[test]
    fn crate_abi_caps_newer_kernels_at_the_known_set() {
        assert_eq!(crate_abi(1), ABI::V1);
        assert_eq!(crate_abi(6), ABI::V6);
        assert_eq!(
            crate_abi(8),
            ABI::V6,
            "ABI 7/8 nie dodaje praw plikowych, ktorych uzywamy"
        );
    }

    /// Uwaga: `restrict()` jest **nieodwracalne** — po `restrict_self` proces
    /// traci dostep do wszystkiego poza workspace i nie da sie tego cofnac.
    /// Dlatego ten test podaje nieistniejacy katalog: wywolanie konczy sie
    /// przed `restrict_self`, wiec nie naklada Landlocka na proces testowy.
    #[test]
    fn canonicalization_failure_is_a_loud_error_not_a_panic() {
        let missing = std::env::temp_dir().join("arndtai-sandbox-nie-ma-takiego-katalogu");
        match restrict(&missing) {
            Err(Error::Failed(why)) => assert!(why.contains("workspace")),
            Ok(_) => panic!("restrict nie moze przyjac nieistniejacego workspace"),
            Err(Error::Unsupported(_)) => {}
            Err(Error::Workspace(_)) => {}
        }
    }

    #[test]
    fn workspace_validation_rejects_system_and_home_directories() {
        assert!(matches!(
            validate_workspace(Path::new("/")),
            Err(Error::Workspace(_))
        ));
        assert!(matches!(
            validate_workspace(Path::new("/etc")),
            Err(Error::Workspace(_))
        ));
        assert!(matches!(
            validate_workspace(Path::new("/proc")),
            Err(Error::Workspace(_))
        ));
        assert!(
            matches!(
                validate_workspace(Path::new("/usr/lib")),
                Err(Error::Workspace(_))
            ),
            "podkatalog /usr musi byc odrzucony"
        );
        assert!(
            matches!(
                validate_workspace(Path::new("/etc/ssl")),
                Err(Error::Workspace(_))
            ),
            "podkatalog /etc musi byc odrzucony"
        );
        assert!(matches!(
            validate_workspace(Path::new("/var")),
            Err(Error::Workspace(_))
        ));
        if let Some(home) = home_dir() {
            assert!(
                matches!(validate_workspace(&home), Err(Error::Workspace(_))),
                "katalog domowy {} musi byc odrzucony",
                home.display()
            );
            if let Some(parent) = home.parent() {
                assert!(
                    matches!(validate_workspace(parent), Err(Error::Workspace(_))),
                    "przodek katalogu domowego {} musi byc odrzucony",
                    parent.display()
                );
            }
        }
    }

    #[test]
    fn workspace_validation_accepts_a_project_directory() {
        let dir = std::env::temp_dir().join(format!(
            "arndtai-sandbox-ws-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_nanos())
                .unwrap_or(0)
        ));
        std::fs::create_dir_all(&dir).unwrap();
        let canonical = std::fs::canonicalize(&dir).unwrap();
        assert!(
            validate_workspace(&canonical).is_ok(),
            "zwykly katalog projektu ma byc dozwolony: {}",
            canonical.display()
        );
        let _ = std::fs::remove_dir_all(&dir);
    }
}
