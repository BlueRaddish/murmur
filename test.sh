#!/usr/bin/env bash
# Test contract: the state machine + a real tiny.en transcription of TTS audio.
set -e
cd "$(dirname "$0")"
python tests/test_murmur.py
python tests/test_phone_input.py --speech
python tests/test_continuous.py
python tests/test_phone_library.py
python tests/test_chord_delay.py
python tests/test_overlay_color.py
python tests/test_memory.py
python tests/test_image_cache.py
python tests/test_window.py
python tests/test_phone_discovery.py
python tests/test_phone_window.py
python tests/test_ui_rules.py
python tests/test_brand.py
python tests/test_prompting_integration.py
python ../prompting/tests/test_promptify.py
python ../prompting/tests/test_connect.py
python ../prompting/tests/test_vault.py
python tests/test_plugins.py
python tests/test_plugins_ui.py
python tests/test_hub_integration.py
