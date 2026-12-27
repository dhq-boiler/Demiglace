        "demiglace_usage" => {
            let usage = db.resource_usage()?;
            Ok(json!({"ok":true, "retained":usage.current[crate::resources::RETAINED],
                      "limit":usage.limits.max_retained_bytes}))
        }
