import importlib
import json
import os
import sys
from pathlib import Path
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from utils.common import get_usernames
from utils.credentials import get_credentials_file, load_credentials
from utils.locations import load_location_config, resolve_location


class TestCompatAndConfig(TestCase):
  def test_get_usernames_strips_whitespace(self):
    with mock.patch.dict(os.environ, {"USERNAMES": " alice , bob, , charlie "}):
      self.assertEqual(get_usernames(), ["alice", "bob", "charlie"])

  def test_credentials_file_read_dynamically(self):
    with mock.patch.dict(os.environ, {"CREDENTIALS_FILE": "custom_creds.json"}):
      self.assertEqual(get_credentials_file(), Path("custom_creds.json"))

  def test_load_credentials_prefers_env_json(self):
    payload = json.dumps({"alice": "secret1", "bob": "secret2"})
    with mock.patch.dict(os.environ, {"SIMASTER_CREDENTIALS": payload}):
      self.assertEqual(load_credentials(), {"alice": "secret1", "bob": "secret2"})

  def test_load_location_config_from_env_json(self):
    loc_json = json.dumps(
      {
        "locations": {
          "desa_a": {"qr_value": 123, "latitude": -7.9, "longitude": 110.2, "radius": 50},
        },
        "user_locations": {"alice": "desa_a"},
        "default_location": "desa_a",
      }
    )
    with mock.patch.dict(
      os.environ,
      {"LOCATIONS_FILE": "nonexistent_locations_file.yaml", "LOCATIONS": loc_json},
    ):
      locations, user_locations, default_loc = load_location_config()
      self.assertIn("desa_a", locations)
      self.assertEqual(resolve_location("alice", locations, user_locations, default_loc).qr_value, 123)
      self.assertEqual(resolve_location("bob", locations, user_locations, default_loc).name, "desa_a")

  def test_dynamic_env_lookup_in_attendance_and_logger(self):
    import utils.attendance as attendance
    import utils.logger as logger

    with mock.patch.dict(
      os.environ,
      {
        "SIMASTER_CLIENT_ID": "cid_123",
        "SIMASTER_CLIENT_SECRET": "csec_456",
        "REPORT_DIR": "custom_reports",
        "LOG_DIR": "custom_logs",
      },
    ):
      self.assertEqual(attendance._get_oauth_config()[0], "cid_123")
      self.assertEqual(attendance._get_oauth_config()[1], "csec_456")
      self.assertEqual(attendance._get_result_file(), Path("custom_reports") / "result.json")
      self.assertEqual(logger.get_log_dir(), Path("custom_logs"))

  def test_oauth_config_missing_returns_clear_error(self):
    import utils.attendance as attendance

    with mock.patch.dict(os.environ, {"SIMASTER_CLIENT_ID": "", "SIMASTER_CLIENT_SECRET": ""}):
      res = attendance._complete_oauth_flow_with_retry("alice", "pass")
      self.assertFalse(res["success"])
      self.assertEqual(res["step"], "config")
      self.assertIn("SIMASTER_CLIENT_ID", res["error"])

  def test_openai_compat_url_normalization_and_availability(self):
    import utils.generative as gen

    self.assertEqual(gen._build_chat_completions_url("http://localhost:11434"), "http://localhost:11434/v1/chat/completions")
    self.assertEqual(gen._build_chat_completions_url("https://api.groq.com/openai/v1"), "https://api.groq.com/openai/v1/chat/completions")
    self.assertEqual(gen._build_chat_completions_url("https://openrouter.ai/api/v1/"), "https://openrouter.ai/api/v1/chat/completions")
    self.assertEqual(gen._build_chat_completions_url("https://example.com/v1/chat/completions"), "https://example.com/v1/chat/completions")

    with mock.patch.dict(os.environ, {"AI_PROVIDER": "none"}):
      self.assertFalse(gen.is_generative_ai_available())
    with mock.patch.dict(os.environ, {"AI_PROVIDER": "openai", "OPENAI_API_KEY": "sk-test", "OPENAI_BASE_URL": ""}):
      self.assertTrue(gen.is_generative_ai_available())
    with mock.patch.dict(os.environ, {"AI_PROVIDER": "openai", "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "http://localhost:1234/v1"}):
      self.assertTrue(gen.is_generative_ai_available())
