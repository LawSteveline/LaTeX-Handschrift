"""Round-trip editable sketches inside LaTeX comments, with conflict detection."""
import base64
import hashlib
import json
import re
import uuid

MARKER = re.compile(r'(?m)^% FORMELBLATT-SKIZZE-V1 ([0-9a-f]{32}) ([0-9a-f]{64}) ([A-Za-z0-9_=-]+)\n(.*?)^% FORMELBLATT-SKIZZE-ENDE \1\n?', re.S)


def make_block(state, code, identifier=None):
    identifier = identifier or uuid.uuid4().hex
    payload = base64.urlsafe_b64encode(json.dumps(state, ensure_ascii=False, separators=(',', ':')).encode()).decode()
    body = code if code.endswith('\n') else code + '\n'
    digest = hashlib.sha256(body.encode()).hexdigest()
    return identifier, f'% FORMELBLATT-SKIZZE-V1 {identifier} {digest} {payload}\n{body}% FORMELBLATT-SKIZZE-ENDE {identifier}\n'


def find_blocks(source):
    result = []
    for match in MARKER.finditer(source):
        try:
            state = json.loads(base64.urlsafe_b64decode(match.group(3)).decode())
            if not isinstance(state, dict) or state.get('version') != 1: continue
            valid = hashlib.sha256(match.group(4).encode()).hexdigest() == match.group(2)
            result.append((match.group(1), match.start(), match.end(), state, valid))
        except (ValueError, UnicodeError, TypeError): continue
    return result
