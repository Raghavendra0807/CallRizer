from app.services.preferences_store import read_preferences, save_preferences


def test_saving_identity_preserves_alert_preferences():
    save_preferences("attention", {"quiet_mode": True})
    save_preferences("identity", {"preferred_name": "Alex", "aliases": ["Al"]})
    assert read_preferences() == {
        "attention": {"quiet_mode": True},
        "identity": {"preferred_name": "Alex", "aliases": ["Al"]},
    }
