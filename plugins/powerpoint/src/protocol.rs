use serde::{Deserialize, Serialize};
use serde_json::Value;

const TIMER_STORAGE_KEY: &str = "powerpoint.timer_started_at";
const MAX_SETTINGS_BYTES: usize = 4 * 1024;
const MAX_BRIDGE_RESPONSE_BYTES: usize = 4 * 1024;
const MAX_TIMER_RECORD_BYTES: usize = 128;
const MAX_QUERY_BYTES: usize = 128;
const MAX_BRIDGE_ERROR_BYTES: usize = 512;
const MAX_SLIDE_OPTIONS: usize = 200;
const MAX_SLIDE: u32 = 100_000;

const BRIDGE_ERROR: &str = "PowerPoint bridge unavailable";
const BRIDGE_UNSUPPORTED_ERROR: &str = "PowerPoint action is not supported on this host";
const BRIDGE_NOT_RUNNING_ERROR: &str = "PowerPoint is not running";
const BRIDGE_PERMISSION_ERROR: &str = "PowerPoint permission is required";
const SETTINGS_ERROR: &str = "Invalid PowerPoint settings";
const STATE_ERROR: &str = "PowerPoint state is invalid";
const CLOCK_ERROR: &str = "System clock unavailable";
const STORAGE_ERROR: &str = "PowerPoint timer could not be saved";
const TIMER_CORRUPT_ERROR: &str = "PowerPoint timer data is corrupt";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum BackendError {
    Bridge(BridgeFailure),
    Storage,
    Clock,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum BridgeFailure {
    Unavailable,
    Unsupported,
    NotRunning,
    Permission,
}

impl BackendError {
    pub(crate) fn from_bridge_message(message: String) -> Self {
        let bounded = if message.len() <= MAX_BRIDGE_ERROR_BYTES {
            message.as_str()
        } else {
            let mut end = MAX_BRIDGE_ERROR_BYTES;
            while !message.is_char_boundary(end) {
                end -= 1;
            }
            &message[..end]
        };
        let lowercase = bounded.to_ascii_lowercase();
        let failure = if lowercase.contains("not supported") || lowercase.contains("unsupported") {
            BridgeFailure::Unsupported
        } else if lowercase.contains("not running")
            || lowercase.contains("isn't running")
            || lowercase.contains("is not open")
        {
            BridgeFailure::NotRunning
        } else if lowercase.contains("permission")
            || lowercase.contains("automation denied")
            || lowercase.contains("not authorized")
        {
            BridgeFailure::Permission
        } else {
            BridgeFailure::Unavailable
        };
        Self::Bridge(failure)
    }

    fn message(self) -> &'static str {
        match self {
            Self::Bridge(BridgeFailure::Unsupported) => BRIDGE_UNSUPPORTED_ERROR,
            Self::Bridge(BridgeFailure::NotRunning) => BRIDGE_NOT_RUNNING_ERROR,
            Self::Bridge(BridgeFailure::Permission) => BRIDGE_PERMISSION_ERROR,
            Self::Bridge(BridgeFailure::Unavailable) => BRIDGE_ERROR,
            Self::Storage => STORAGE_ERROR,
            Self::Clock => CLOCK_ERROR,
        }
    }
}

pub(crate) trait HostServices {
    fn bridge_call(&mut self, method: &str, args_json: &str) -> Result<String, BackendError>;
    fn storage_get(&mut self, key: &str) -> Option<String>;
    fn storage_set(&mut self, key: &str, value: &str) -> Result<(), BackendError>;
    fn now_unix_ms(&mut self) -> Result<u64, BackendError>;
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Action {
    Start,
    End,
    Next,
    Previous,
    Goto,
    Black,
    White,
    Pen,
    Laser,
    TimerReset,
}

impl Action {
    fn parse(action_id: &str) -> Result<Self, String> {
        match action_id {
            "start" => Ok(Self::Start),
            "end" => Ok(Self::End),
            "next" => Ok(Self::Next),
            "previous" => Ok(Self::Previous),
            "goto" => Ok(Self::Goto),
            "black" => Ok(Self::Black),
            "white" => Ok(Self::White),
            "pen" => Ok(Self::Pen),
            "laser" => Ok(Self::Laser),
            "timer_reset" => Ok(Self::TimerReset),
            _ => Err("Unknown PowerPoint action".into()),
        }
    }
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct BridgeState {
    running: bool,
    slide: u32,
    total: u32,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct TimerRecord {
    started_at_ms: u64,
}

pub(crate) fn execute(
    host: &mut impl HostServices,
    action_id: &str,
    settings_json: &str,
) -> Result<String, String> {
    let action = Action::parse(action_id)?;
    let slide = validate_settings(action, settings_json, true)?;

    match action {
        Action::Start => {
            let before = state(host)?;
            call(host, "start", r#"{"from":null}"#)?;
            let after = state(host)?;
            if !after.running {
                return Err("PowerPoint did not start the presentation".into());
            }
            if !before.running {
                let now = now(host)?;
                write_timer(host, now)?;
                Ok("Presentation started".into())
            } else {
                Ok("Presentation already live".into())
            }
        }
        Action::End => {
            call(host, "end", "{}")?;
            Ok("Presentation ended".into())
        }
        Action::Next => {
            call(host, "next", "{}")?;
            Ok("Next slide".into())
        }
        Action::Previous => {
            call(host, "previous", "{}")?;
            Ok("Previous slide".into())
        }
        Action::Goto => {
            let slide = slide.expect("goto settings require a slide");
            let args = serde_json::to_string(&serde_json::json!({ "n": slide }))
                .map_err(|_| SETTINGS_ERROR)?;
            call(host, "goto", &args)?;
            Ok(format!("Slide {slide}"))
        }
        Action::Black => {
            call(host, "screen", r#"{"mode":"black"}"#)?;
            Ok("Black screen".into())
        }
        Action::White => {
            call(host, "screen", r#"{"mode":"white"}"#)?;
            Ok("White screen".into())
        }
        Action::Pen => {
            call(host, "pointer", r#"{"mode":"pen"}"#)?;
            Ok("Pen pointer".into())
        }
        Action::Laser => {
            call(host, "pointer", r#"{"mode":"laser"}"#)?;
            Ok("Laser pointer".into())
        }
        Action::TimerReset => {
            if !state(host)?.running {
                return Err("PowerPoint is not running".into());
            }
            let now = now(host)?;
            write_timer(host, now)?;
            Ok("Timer reset".into())
        }
    }
}

pub(crate) fn status(
    host: &mut impl HostServices,
    action_id: &str,
    settings_json: &str,
) -> Result<String, String> {
    let action = Action::parse(action_id)?;
    validate_settings(action, settings_json, true)?;
    let state = state(host)?;

    match action {
        Action::Start | Action::End => Ok(if state.running { "Live" } else { "Bereit" }.into()),
        Action::TimerReset => {
            if !state.running {
                return Ok("Offline".into());
            }
            let elapsed = match read_timer(host)? {
                Some(started_at_ms) => now(host)?.saturating_sub(started_at_ms),
                None => 0,
            };
            Ok(format_elapsed(elapsed))
        }
        Action::Next
        | Action::Previous
        | Action::Goto
        | Action::Black
        | Action::White
        | Action::Pen
        | Action::Laser => {
            if state.running {
                Ok(format!("{}/{}", state.slide, state.total))
            } else {
                Ok("Offline".into())
            }
        }
    }
}

pub(crate) fn options(
    host: &mut impl HostServices,
    action_id: &str,
    field: &str,
    settings_json: &str,
    query: &str,
) -> Result<Vec<(String, String)>, String> {
    if action_id != "goto" || field != "slide" {
        return Err("Unknown PowerPoint options field".into());
    }
    validate_settings(Action::Goto, settings_json, false)?;
    if query.len() > MAX_QUERY_BYTES {
        return Err("PowerPoint options query is too long".into());
    }

    let state = state(host)?;
    if !state.running {
        return Ok(Vec::new());
    }
    let query = query.to_lowercase();
    Ok((1..=state.total)
        .filter_map(|slide| {
            let value = slide.to_string();
            let label = format!("Slide {slide}");
            (value.contains(&query) || label.to_lowercase().contains(&query))
                .then_some((value, label))
        })
        .take(MAX_SLIDE_OPTIONS)
        .collect())
}

fn call(host: &mut impl HostServices, method: &str, args_json: &str) -> Result<(), String> {
    host.bridge_call(method, args_json)
        .map(|_| ())
        .map_err(|error| error.message().into())
}

fn state(host: &mut impl HostServices) -> Result<BridgeState, String> {
    let payload = host
        .bridge_call("state", "{}")
        .map_err(|error| error.message().to_owned())?;
    if payload.len() > MAX_BRIDGE_RESPONSE_BYTES {
        return Err(STATE_ERROR.into());
    }
    let state: BridgeState = serde_json::from_str(&payload).map_err(|_| STATE_ERROR)?;
    if state.running
        && (state.slide == 0
            || state.total == 0
            || state.slide > state.total
            || state.total > MAX_SLIDE)
    {
        return Err(STATE_ERROR.into());
    }
    Ok(state)
}

fn validate_settings(
    action: Action,
    settings_json: &str,
    require_goto_slide: bool,
) -> Result<Option<u32>, String> {
    if settings_json.len() > MAX_SETTINGS_BYTES {
        return Err(SETTINGS_ERROR.into());
    }
    let value: Value = serde_json::from_str(settings_json).map_err(|_| SETTINGS_ERROR)?;
    let object = value.as_object().ok_or(SETTINGS_ERROR)?;

    if action == Action::Goto {
        if object.keys().any(|key| key != "slide") {
            return Err(SETTINGS_ERROR.into());
        }
        return match object.get("slide") {
            Some(slide) => parse_slide(slide).map(Some),
            None if require_goto_slide => Err(SETTINGS_ERROR.into()),
            None => Ok(None),
        };
    }

    if object.is_empty() {
        Ok(None)
    } else {
        Err(SETTINGS_ERROR.into())
    }
}

fn parse_slide(value: &Value) -> Result<u32, String> {
    let parsed = match value {
        Value::String(text) => {
            if text.is_empty()
                || text.len() > 6
                || text.starts_with('0')
                || !text.bytes().all(|byte| byte.is_ascii_digit())
            {
                return Err(SETTINGS_ERROR.into());
            }
            text.parse::<u32>().map_err(|_| SETTINGS_ERROR)?
        }
        Value::Number(number) => {
            if let Some(integer) = number.as_u64() {
                integer.try_into().map_err(|_| SETTINGS_ERROR)?
            } else {
                let number = number.as_f64().ok_or(SETTINGS_ERROR)?;
                if !number.is_finite()
                    || number < 1.0
                    || number.fract() != 0.0
                    || number > f64::from(u32::MAX)
                {
                    return Err(SETTINGS_ERROR.into());
                }
                number as u32
            }
        }
        _ => return Err(SETTINGS_ERROR.into()),
    };
    if (1..=MAX_SLIDE).contains(&parsed) {
        Ok(parsed)
    } else {
        Err(SETTINGS_ERROR.into())
    }
}

fn now(host: &mut impl HostServices) -> Result<u64, String> {
    host.now_unix_ms().map_err(|_| CLOCK_ERROR.into())
}

fn read_timer(host: &mut impl HostServices) -> Result<Option<u64>, String> {
    let Some(value) = host.storage_get(TIMER_STORAGE_KEY) else {
        return Ok(None);
    };
    if value.len() > MAX_TIMER_RECORD_BYTES {
        return Err(TIMER_CORRUPT_ERROR.into());
    }
    let record: TimerRecord = serde_json::from_str(&value).map_err(|_| TIMER_CORRUPT_ERROR)?;
    Ok(Some(record.started_at_ms))
}

fn write_timer(host: &mut impl HostServices, started_at_ms: u64) -> Result<(), String> {
    let value = serde_json::to_string(&TimerRecord { started_at_ms }).map_err(|_| STORAGE_ERROR)?;
    if value.len() > MAX_TIMER_RECORD_BYTES {
        return Err(STORAGE_ERROR.into());
    }
    host.storage_set(TIMER_STORAGE_KEY, &value)
        .map_err(|_| STORAGE_ERROR.into())
}

fn format_elapsed(elapsed_ms: u64) -> String {
    let seconds = elapsed_ms / 1_000;
    let hours = seconds / 3_600;
    let minutes = (seconds % 3_600) / 60;
    let seconds = seconds % 60;
    if hours == 0 {
        format!("{minutes:02}:{seconds:02}")
    } else {
        format!("{hours:02}:{minutes:02}:{seconds:02}")
    }
}

#[cfg(test)]
mod tests {
    use std::collections::{HashMap, VecDeque};

    use super::*;

    #[derive(Clone, Debug, PartialEq, Eq)]
    struct Call {
        method: String,
        args: String,
    }

    #[derive(Default)]
    struct MockHost {
        states: VecDeque<Result<String, BackendError>>,
        calls: Vec<Call>,
        storage: HashMap<String, String>,
        writes: Vec<(String, String)>,
        now_ms: u64,
        bridge_failure: Option<BackendError>,
        storage_failed: bool,
        clock_failed: bool,
    }

    impl MockHost {
        fn with_states(states: &[&str]) -> Self {
            Self {
                states: states.iter().map(|value| Ok((*value).to_owned())).collect(),
                ..Self::default()
            }
        }

        fn assert_call(&self, method: &str, args: &str) {
            assert!(self.calls.contains(&Call {
                method: method.to_owned(),
                args: args.to_owned(),
            }));
        }
    }

    impl HostServices for MockHost {
        fn bridge_call(&mut self, method: &str, args_json: &str) -> Result<String, BackendError> {
            self.calls.push(Call {
                method: method.to_owned(),
                args: args_json.to_owned(),
            });
            if let Some(error) = self.bridge_failure {
                return Err(error);
            }
            if method == "state" {
                self.states
                    .pop_front()
                    .unwrap_or_else(|| Ok(r#"{"running":false,"slide":0,"total":0}"#.into()))
            } else {
                Ok("{}".into())
            }
        }

        fn storage_get(&mut self, key: &str) -> Option<String> {
            self.storage.get(key).cloned()
        }

        fn storage_set(&mut self, key: &str, value: &str) -> Result<(), BackendError> {
            if self.storage_failed {
                return Err(BackendError::Storage);
            }
            self.writes.push((key.to_owned(), value.to_owned()));
            self.storage.insert(key.to_owned(), value.to_owned());
            Ok(())
        }

        fn now_unix_ms(&mut self) -> Result<u64, BackendError> {
            if self.clock_failed {
                Err(BackendError::Clock)
            } else {
                Ok(self.now_ms)
            }
        }
    }

    #[test]
    fn maps_fixed_actions_to_the_bridge_contract() {
        let cases = [
            ("end", "{}", "end", "{}"),
            ("next", "{}", "next", "{}"),
            ("previous", "{}", "previous", "{}"),
            ("goto", r#"{"slide":"5"}"#, "goto", r#"{"n":5}"#),
            ("black", "{}", "screen", r#"{"mode":"black"}"#),
            ("white", "{}", "screen", r#"{"mode":"white"}"#),
            ("pen", "{}", "pointer", r#"{"mode":"pen"}"#),
            ("laser", "{}", "pointer", r#"{"mode":"laser"}"#),
        ];
        for (action, settings, method, args) in cases {
            let mut host = MockHost::default();
            assert!(execute(&mut host, action, settings).is_ok(), "{action}");
            host.assert_call(method, args);
        }
    }

    #[test]
    fn start_records_only_a_false_to_true_transition() {
        let mut host = MockHost::with_states(&[
            r#"{"running":false,"slide":0,"total":12}"#,
            r#"{"running":true,"slide":1,"total":12}"#,
        ]);
        host.now_ms = 1_750_000_000_123;
        assert_eq!(
            execute(&mut host, "start", "{}"),
            Ok("Presentation started".into())
        );
        assert_eq!(
            host.storage.get(TIMER_STORAGE_KEY).map(String::as_str),
            Some(r#"{"started_at_ms":1750000000123}"#)
        );
        assert_eq!(host.writes.len(), 1);
        assert_eq!(
            host.calls,
            [
                Call {
                    method: "state".into(),
                    args: "{}".into(),
                },
                Call {
                    method: "start".into(),
                    args: r#"{"from":null}"#.into(),
                },
                Call {
                    method: "state".into(),
                    args: "{}".into(),
                },
            ]
        );
    }

    #[test]
    fn start_does_not_reset_an_existing_presentation_timer() {
        let mut host = MockHost::with_states(&[
            r#"{"running":true,"slide":2,"total":12}"#,
            r#"{"running":true,"slide":2,"total":12}"#,
        ]);
        assert_eq!(
            execute(&mut host, "start", "{}"),
            Ok("Presentation already live".into())
        );
        assert!(host.writes.is_empty());
    }

    #[test]
    fn timer_reset_only_writes_while_running() {
        let mut stopped = MockHost::with_states(&[r#"{"running":false,"slide":0,"total":12}"#]);
        assert_eq!(
            execute(&mut stopped, "timer_reset", "{}"),
            Err("PowerPoint is not running".into())
        );
        assert!(stopped.writes.is_empty());

        let mut running = MockHost::with_states(&[r#"{"running":true,"slide":2,"total":12}"#]);
        running.now_ms = 42_000;
        assert_eq!(
            execute(&mut running, "timer_reset", "{}"),
            Ok("Timer reset".into())
        );
        assert_eq!(
            running.storage.get(TIMER_STORAGE_KEY).map(String::as_str),
            Some(r#"{"started_at_ms":42000}"#)
        );
    }

    #[test]
    fn validates_action_ids_and_settings_without_reflecting_input() {
        let mut host = MockHost::default();
        assert_eq!(
            execute(&mut host, "next; secret", "{}"),
            Err("Unknown PowerPoint action".into())
        );
        assert_eq!(
            execute(&mut host, "next", r#"{"secret":"value"}"#),
            Err(SETTINGS_ERROR.into())
        );
        for settings in [
            r#"{"slide":"0"}"#,
            r#"{"slide":"01"}"#,
            r#"{"slide":"2; echo secret"}"#,
            r#"{"slide":-1}"#,
            r#"{"slide":1.5}"#,
            r#"{"slide":null}"#,
        ] {
            assert_eq!(
                execute(&mut host, "goto", settings),
                Err(SETTINGS_ERROR.into()),
                "{settings}"
            );
        }
        assert!(host.calls.is_empty());
        assert!(execute(&mut host, "goto", r#"{"slide":2.0}"#).is_ok());
        assert!(execute(&mut host, "goto", r#"{"slide":3}"#).is_ok());
    }

    #[test]
    fn reports_live_status_for_navigation_and_lifecycle_actions() {
        for action in ["next", "previous", "goto", "black", "white", "pen", "laser"] {
            let mut host = MockHost::with_states(&[r#"{"running":true,"slide":3,"total":12}"#]);
            let settings = if action == "goto" {
                r#"{"slide":"3"}"#
            } else {
                "{}"
            };
            assert_eq!(status(&mut host, action, settings), Ok("3/12".into()));
        }

        let mut offline = MockHost::with_states(&[r#"{"running":false,"slide":0,"total":0}"#]);
        assert_eq!(status(&mut offline, "next", "{}"), Ok("Offline".into()));
        let mut live = MockHost::with_states(&[r#"{"running":true,"slide":1,"total":12}"#]);
        assert_eq!(status(&mut live, "start", "{}"), Ok("Live".into()));
        let mut ready = MockHost::with_states(&[r#"{"running":false,"slide":0,"total":0}"#]);
        assert_eq!(status(&mut ready, "end", "{}"), Ok("Bereit".into()));
    }

    #[test]
    fn formats_timer_status_and_rejects_corrupt_storage() {
        let mut short = MockHost::with_states(&[r#"{"running":true,"slide":1,"total":12}"#]);
        short.now_ms = 65_000;
        short
            .storage
            .insert(TIMER_STORAGE_KEY.into(), r#"{"started_at_ms":0}"#.into());
        assert_eq!(status(&mut short, "timer_reset", "{}"), Ok("01:05".into()));

        let mut long = MockHost::with_states(&[r#"{"running":true,"slide":1,"total":12}"#]);
        long.now_ms = 3_726_000;
        long.storage
            .insert(TIMER_STORAGE_KEY.into(), r#"{"started_at_ms":0}"#.into());
        assert_eq!(
            status(&mut long, "timer_reset", "{}"),
            Ok("01:02:06".into())
        );

        let mut missing = MockHost::with_states(&[r#"{"running":true,"slide":1,"total":12}"#]);
        assert_eq!(
            status(&mut missing, "timer_reset", "{}"),
            Ok("00:00".into())
        );

        let mut corrupt = MockHost::with_states(&[r#"{"running":true,"slide":1,"total":12}"#]);
        corrupt
            .storage
            .insert(TIMER_STORAGE_KEY.into(), "not-json-secret".into());
        assert_eq!(
            status(&mut corrupt, "timer_reset", "{}"),
            Err(TIMER_CORRUPT_ERROR.into())
        );

        let mut oversized = MockHost::with_states(&[r#"{"running":true,"slide":1,"total":12}"#]);
        oversized.storage.insert(
            TIMER_STORAGE_KEY.into(),
            "x".repeat(MAX_TIMER_RECORD_BYTES + 1),
        );
        assert_eq!(
            status(&mut oversized, "timer_reset", "{}"),
            Err(TIMER_CORRUPT_ERROR.into())
        );
    }

    #[test]
    fn options_list_slides_filter_queries_and_handle_stopped_presentations() {
        let mut host = MockHost::with_states(&[r#"{"running":true,"slide":3,"total":12}"#]);
        assert_eq!(
            options(&mut host, "goto", "slide", "{}", "SLIDE 1").unwrap(),
            vec![
                ("1".into(), "Slide 1".into()),
                ("10".into(), "Slide 10".into()),
                ("11".into(), "Slide 11".into()),
                ("12".into(), "Slide 12".into()),
            ]
        );

        let mut stopped = MockHost::with_states(&[r#"{"running":false,"slide":0,"total":12}"#]);
        assert_eq!(
            options(&mut stopped, "goto", "slide", "{}", ""),
            Ok(Vec::new())
        );

        let mut large = MockHost::with_states(&[r#"{"running":true,"slide":3,"total":500}"#]);
        let choices = options(&mut large, "goto", "slide", "{}", "").unwrap();
        assert_eq!(choices.len(), MAX_SLIDE_OPTIONS);
        assert_eq!(choices.last(), Some(&("200".into(), "Slide 200".into())));
    }

    #[test]
    fn bridge_state_and_backend_errors_are_sanitized() {
        let mut invalid =
            MockHost::with_states(&[r#"{"running":true,"slide":2,"total":1,"secret":"x"}"#]);
        assert_eq!(status(&mut invalid, "next", "{}"), Err(STATE_ERROR.into()));

        let mut failed = MockHost {
            bridge_failure: Some(BackendError::Bridge(BridgeFailure::Unavailable)),
            ..MockHost::default()
        };
        assert_eq!(status(&mut failed, "next", "{}"), Err(BRIDGE_ERROR.into()));
        let unsupported = BackendError::from_bridge_message(
            "laser pointer is not supported on macOS; private-document-path".into(),
        );
        assert_eq!(unsupported.message(), BRIDGE_UNSUPPORTED_ERROR);
        assert!(!unsupported.message().contains("private-document-path"));
        let mut unsupported_host = MockHost {
            bridge_failure: Some(unsupported),
            ..MockHost::default()
        };
        assert_eq!(
            execute(&mut unsupported_host, "laser", "{}"),
            Err(BRIDGE_UNSUPPORTED_ERROR.into())
        );

        let mut storage_failed =
            MockHost::with_states(&[r#"{"running":true,"slide":1,"total":1}"#]);
        storage_failed.storage_failed = true;
        assert_eq!(
            execute(&mut storage_failed, "timer_reset", "{}"),
            Err(STORAGE_ERROR.into())
        );
    }
}
