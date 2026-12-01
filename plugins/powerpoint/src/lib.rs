#[cfg(any(target_arch = "wasm32", test))]
mod protocol;

#[cfg(target_arch = "wasm32")]
mod wasm {
    use std::time::{SystemTime, UNIX_EPOCH};

    use super::protocol::{self, BackendError, HostServices};

    struct WasiHost;

    impl HostServices for WasiHost {
        fn bridge_call(&mut self, method: &str, args_json: &str) -> Result<String, BackendError> {
            wsd_plugin_sdk::host_bridge::call("powerpoint", method, args_json)
                .map_err(BackendError::from_bridge_message)
        }

        fn storage_get(&mut self, key: &str) -> Option<String> {
            wsd_plugin_sdk::host_storage::get(key)
        }

        fn storage_set(&mut self, key: &str, value: &str) -> Result<(), BackendError> {
            wsd_plugin_sdk::host_storage::set(key, value).map_err(|_| BackendError::Storage)
        }

        fn now_unix_ms(&mut self) -> Result<u64, BackendError> {
            let milliseconds = SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map_err(|_| BackendError::Clock)?
                .as_millis();
            milliseconds.try_into().map_err(|_| BackendError::Clock)
        }
    }

    struct PowerPointPlugin;

    impl wsd_plugin_sdk::Plugin for PowerPointPlugin {
        fn execute(action_id: String, settings_json: String) -> Result<String, String> {
            protocol::execute(&mut WasiHost, &action_id, &settings_json)
        }

        fn status(action_id: String, settings_json: String) -> Result<String, String> {
            protocol::status(&mut WasiHost, &action_id, &settings_json)
        }

        fn options(
            action_id: String,
            field: String,
            settings_json: String,
            query: String,
        ) -> Result<Vec<(String, String)>, String> {
            protocol::options(&mut WasiHost, &action_id, &field, &settings_json, &query)
        }
    }

    wsd_plugin_sdk::export_plugin!(PowerPointPlugin);
}
