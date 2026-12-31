from archive import HERE,verify
import hashlib,json
def hashes():
    verify()
    return {p.name:hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted([*HERE.glob('*.py'),HERE/'publication.lock.json',HERE/'acceptance.json',HERE/'acceptance_key.json'])}
def verify_freeze():
    if hashes()!=json.loads((HERE/'publication_gate.json').read_text()):
        raise RuntimeError('Publication validation inputs changed')
