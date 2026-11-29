//! Versions and version ranges as Ansible Galaxy reads them (semantic versions,
//! `ansible-galaxy` ranges such as `>=12.0.0,<13.0.0`) and the loose Ansible core
//! versions of role metadata and `meta/runtime.yml`.

use std::cmp::Ordering;
use std::sync::LazyLock;

use regex::Regex;

static SEMVER: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-((?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*))?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$",
    )
    .expect("valid semantic version pattern")
});

/// One pre-release identifier: numbers sort before text, numbers numerically.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord)]
enum Identifier {
    Number(u64),
    Text(String),
}

/// A semantic version (build metadata is ignored, as in comparisons).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Version {
    core: [u64; 3],
    pre: Vec<Identifier>,
}

impl Version {
    /// A strict semantic version, or None.
    pub fn parse(text: &str) -> Option<Self> {
        let captures = SEMVER.captures(text.trim())?;
        let number = |index: usize| -> Option<u64> { captures.get(index)?.as_str().parse().ok() };
        let core = [number(1)?, number(2)?, number(3)?];
        let pre = captures
            .get(4)
            .map(|pre| {
                pre.as_str()
                    .split('.')
                    .map(|part| match part.parse::<u64>() {
                        Ok(value) if part.bytes().all(|byte| byte.is_ascii_digit()) => {
                            Identifier::Number(value)
                        }
                        _ => Identifier::Text(part.to_owned()),
                    })
                    .collect()
            })
            .unwrap_or_default();
        Some(Self { core, pre })
    }

    pub fn is_prerelease(&self) -> bool {
        !self.pre.is_empty()
    }
}

impl Ord for Version {
    fn cmp(&self, other: &Self) -> Ordering {
        self.core
            .cmp(&other.core)
            .then_with(|| match (self.pre.is_empty(), other.pre.is_empty()) {
                (true, true) => Ordering::Equal,
                (true, false) => Ordering::Greater,
                (false, true) => Ordering::Less,
                (false, false) => self.pre.cmp(&other.pre),
            })
    }
}

impl PartialOrd for Version {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

/// A comparison operator of a Galaxy range.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Operator {
    Equal,
    NotEqual,
    Greater,
    GreaterOrEqual,
    Less,
    LessOrEqual,
}

/// A Galaxy dependency range: `*`, or comma-separated `[op]version` terms
/// that must all hold (a bare version means `==`).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Constraint {
    terms: Vec<(Operator, Version)>,
}

impl Constraint {
    pub fn parse(text: &str) -> Result<Self, String> {
        let text = text.trim();
        if text == "*" {
            return Ok(Self { terms: Vec::new() });
        }
        if text.is_empty() {
            return Err("an empty range; write * for any version".to_owned());
        }
        let mut terms = Vec::new();
        for term in text.split(',') {
            let term = term.trim();
            let (operator, rest) = [
                (">=", Operator::GreaterOrEqual),
                ("<=", Operator::LessOrEqual),
                ("!=", Operator::NotEqual),
                ("==", Operator::Equal),
                (">", Operator::Greater),
                ("<", Operator::Less),
                ("=", Operator::Equal),
            ]
            .into_iter()
            .find_map(|(prefix, operator)| term.strip_prefix(prefix).map(|rest| (operator, rest)))
            .unwrap_or((Operator::Equal, term));
            let Some(version) = Version::parse(rest) else {
                return Err(format!(
                    "\"{term}\" is not an operator and a semantic version"
                ));
            };
            terms.push((operator, version));
        }
        Ok(Self { terms })
    }

    /// True when the range excludes old versions (a `>=`, `>` or `==` term).
    pub fn has_lower_bound(&self) -> bool {
        self.terms.iter().any(|(operator, _)| {
            matches!(
                operator,
                Operator::GreaterOrEqual | Operator::Greater | Operator::Equal
            )
        })
    }

    /// True when `version` satisfies every term. A pre-release only satisfies a
    /// range that names a pre-release of the same core version, as in Galaxy.
    pub fn allows(&self, version: &Version) -> bool {
        if version.is_prerelease()
            && !self
                .terms
                .iter()
                .any(|(_, bound)| bound.is_prerelease() && bound.core == version.core)
        {
            return false;
        }
        self.terms.iter().all(|(operator, bound)| match operator {
            Operator::Equal => version == bound,
            Operator::NotEqual => version != bound,
            Operator::Greater => version > bound,
            Operator::GreaterOrEqual => version >= bound,
            Operator::Less => version < bound,
            Operator::LessOrEqual => version <= bound,
        })
    }
}

/// A loose Ansible version such as `2.15` or `2.15.0`, as three numbers.
pub fn loose(text: &str) -> Option<[u64; 3]> {
    let parts: Vec<&str> = text.trim().split('.').collect();
    if parts.is_empty() || parts.len() > 3 {
        return None;
    }
    let mut numbers = [0_u64; 3];
    for (slot, part) in numbers.iter_mut().zip(&parts) {
        if part.is_empty() || !part.bytes().all(|byte| byte.is_ascii_digit()) {
            return None;
        }
        *slot = part.parse().ok()?;
    }
    Some(numbers)
}

/// The `>=` floor of a Python-style range such as `>=2.15.0` or `>=2.15,<3`;
/// None when a term is not `op version` or there is no single `>=` term.
pub fn python_floor(text: &str) -> Option<[u64; 3]> {
    let mut floor = None;
    for term in text.split(',') {
        let term = term.trim();
        let rest = [">=", "<=", "==", "!=", "~=", ">", "<"]
            .into_iter()
            .find_map(|prefix| term.strip_prefix(prefix))?;
        let version = loose(rest)?;
        if term.starts_with(">=") {
            if floor.is_some() {
                return None;
            }
            floor = Some(version);
        }
    }
    floor
}

#[cfg(test)]
mod tests {
    use super::*;

    fn version(text: &str) -> Version {
        Version::parse(text).unwrap_or_else(|| panic!("{text} is a version"))
    }

    #[test]
    fn semantic_versions() {
        assert!(Version::parse("1.2.3").is_some());
        assert!(Version::parse("1.2.3-rc.1+build.5").is_some());
        for bad in ["1.2", "01.2.3", "1.2.3-", "v1.2.3", "1.2.x", ""] {
            assert!(Version::parse(bad).is_none(), "{bad} is not a version");
        }
    }

    #[test]
    fn ordering_follows_semver() {
        assert!(version("1.0.0-alpha") < version("1.0.0-alpha.1"));
        assert!(version("1.0.0-alpha.1") < version("1.0.0-beta"));
        assert!(version("1.0.0-beta.2") < version("1.0.0-beta.11"));
        assert!(version("1.0.0-rc.1") < version("1.0.0"));
        assert!(version("1.9.0") < version("1.10.0"));
        assert_eq!(version("1.0.0+a"), version("1.0.0+b"));
    }

    #[test]
    fn ranges() {
        let range = Constraint::parse(">=12.0.0,<13.0.0").expect("valid range");
        assert!(range.has_lower_bound());
        assert!(range.allows(&version("12.0.0")));
        assert!(range.allows(&version("12.4.1")));
        assert!(!range.allows(&version("13.0.0")));
        assert!(!range.allows(&version("11.9.9")));
        assert!(!range.allows(&version("12.5.0-rc.1")));
        let any = Constraint::parse("*").expect("valid range");
        assert!(!any.has_lower_bound());
        assert!(any.allows(&version("1.0.0")));
        let exact = Constraint::parse("2.1.0").expect("valid range");
        assert!(exact.allows(&version("2.1.0")) && !exact.allows(&version("2.1.1")));
        let pre = Constraint::parse(">=3.0.0-beta.1").expect("valid range");
        assert!(pre.allows(&version("3.0.0-beta.2")));
        for bad in ["", ">=12", "~>1.0.0", ">=1.0.0,,"] {
            assert!(Constraint::parse(bad).is_err(), "{bad} is not a range");
        }
    }

    #[test]
    fn loose_and_python_floors() {
        assert_eq!(loose("2.15"), Some([2, 15, 0]));
        assert_eq!(loose("2.15.3"), Some([2, 15, 3]));
        assert_eq!(loose("2.x"), None);
        assert_eq!(python_floor(">=2.15.0"), Some([2, 15, 0]));
        assert_eq!(python_floor(">=2.15, <3"), Some([2, 15, 0]));
        assert_eq!(python_floor("<3"), None);
        assert_eq!(python_floor("2.15"), None);
    }
}
