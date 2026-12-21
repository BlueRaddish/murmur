"""Verify the actual installed prompting dependency and the Murmur host boundary."""
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from prompting import connect, promptify, vault
import window

assert (window.promptify, window.connect, window.vault) == (promptify, connect, vault)
assert not Path(promptify.__file__).resolve().is_relative_to(root)
assert not (root/'promptify.txt').exists()
assert 'Fidelity' in promptify.system_prompt()
assert promptify.SYSTEM_FILE.parent == Path(promptify.__file__).parent
with tempfile.TemporaryDirectory() as work, patch.object(promptify,'run_cli_engine') as engine:
    engine.return_value = (dict(prompt='Draft from the package.',questions=[]),{})
    result = promptify.draft(dict(prompt_engine='claude'),'Keep the short version.',workdir=work)
    assert result['prompts']==['Draft from the package.']
    assert 'Keep the short version.' in engine.call_args.args[1]
    promptify.draft(dict(prompt_engine='claude'), 'Original', prompts=['User edit'],
                    questions=[{'q':'Count?'},{'q':'Where?'}], answers='In src, five.',
                    workdir=work)
    msg = engine.call_args.args[1]
    assert 'User edit' in msg and '2. Where?' in msg and '<spoken_reply>\nIn src, five.' in msg
print('Murmur uses the installed Promptify package, rubric and provider hooks.')
