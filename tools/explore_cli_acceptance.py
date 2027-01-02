"""Independent, unscored simulator acceptance for the natural-language CLI."""
import argparse
from contextlib import contextmanager
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from urllib import request

from pocket_dive import NoRedirect
from pocketdive_routes.explore import check

# These cases belong to this acceptance harness, not any frozen eval corpus.
QUERIES = {
    'android': ('Find the display size preview page.', '帮我找到显示大小页面', 'display size'),
    'ios': ('Find the About page in Settings.', '帮我找到设置里的关于本机页面', 'about'),
}
CASES = tuple((provider, lang) for provider in ('local', 'openai-compatible') for lang in ('en', 'zh'))


@contextmanager
def byom_gateway(folder):
    """Real HTTPS+auth to the real local model, with a distinct configured alias.

    Temporary credentials and TLS keys never enter uploaded artifacts. This
    exercises BYOM transport without a private third-party API subscription.
    """
    journal = []
    token = secrets.token_hex(32)
    with tempfile.TemporaryDirectory(prefix='pd-byom-') as private:
        private = Path(private)
        config = private/'certificate.cnf'
        config.write_text('[req]\nprompt=no\ndistinguished_name=dn\nx509_extensions=ext\n'
                          '[dn]\nCN=PocketDive CI\n[ext]\nsubjectAltName=IP:127.0.0.1\n'
                          'basicConstraints=critical,CA:TRUE\nkeyUsage=critical,digitalSignature,keyEncipherment,keyCertSign\n'
                          'extendedKeyUsage=serverAuth\n')
        cert, keyfile = private/'cert.pem', private/'key.pem'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
                        '-config',str(config),'-keyout',str(keyfile),'-out',str(cert)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        opener = request.build_opener(request.ProxyHandler({}), NoRedirect())

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                try:
                    check(self.path == '/v1/chat/completions', 'wrong path')
                    check(hmac.compare_digest(self.headers.get('Authorization',''), 'Bearer '+token), 'wrong token')
                    size = int(self.headers.get('Content-Length','0'))
                    check(0 < size <= 24000, 'oversized input')
                    payload = json.loads(self.rfile.read(size))
                    check(payload['model'] == 'ci-user-model', 'wrong model alias')
                    check(all(type(m['content']) is str for m in payload['messages']), 'non-text input')
                    payload['model'] = 'local-qwen'
                    data = json.dumps(payload).encode()
                    req = request.Request('http://127.0.0.1:8080/v1/chat/completions', data,
                                          {'Content-Type':'application/json'})
                    with opener.open(req, timeout=120) as answer:
                        response = answer.read(1_000_001)
                    check(len(response) <= 1_000_000, 'oversized response')
                    parsed = json.loads(response)
                    check(parsed.get('choices'), 'missing real inference')
                    journal.append(dict(alias='ci-user-model', backend='local-qwen', authenticated=True,
                                        text_only=True, https=True, input_bytes=size,
                                        response_sha256=hashlib.sha256(response).hexdigest(),
                                        usage=parsed.get('usage', {})))
                    self.send_response(200)
                    self.send_header('Content-Type','application/json')
                    self.send_header('Content-Length',str(len(response)))
                    self.end_headers()
                    self.wfile.write(response)
                except Exception:
                    self.send_error(502, 'BYOM acceptance gateway stopped')

        server = ThreadingHTTPServer(('127.0.0.1',0), Handler)
        server.daemon_threads = True
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, keyfile)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield dict(url=f'https://127.0.0.1:{server.server_port}/v1', token=token, cert=str(cert), journal=journal)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=10)
            (folder/'byom-transport.json').write_text(json.dumps(journal, indent=2))


def verify_result(result, expected):
    check(result.get('success') is True and result.get('target') == expected and result.get('match') == 'title',
          'CLI destination contract failed')
    actions = result.get('actions', [])
    check(len(actions) >= 2 and all(a.get('returned') is True and a.get('dispatched') is True and a.get('guard')
                                  for a in actions), 'missing guarded input receipts')
    check(sum(a.get('changed') is True for a in actions) >= 2, 'no multi-step exploration')
    check(result.get('hints'), 'model navigation was not exercised')
    readback = result.get('readback', {})
    goal = readback.get('goal', {})
    check(goal.get('text') == expected and goal.get('heading') is True and goal.get('visual',{}).get('rect') and
          goal.get('visual',{}).get('confidence',0) >= 65, 'missing independent native/visual destination')
    observations = result.get('observations', [])
    check(observations and readback.get('id') != observations[-1].get('id') and
          readback.get('view',{}).get('signature') == observations[-1].get('view',{}).get('signature'),
          'readback was not separate and consistent')


def run_cases(app, restart, extra, root, gateway):
    english, chinese, expected = QUERIES[app]
    summary = []
    try:
        for provider, lang in CASES:
            uid = provider+'-'+lang
            row = dict(case=uid, app=app, provider=provider, language=lang, success=False)
            summary.append(row)
            restart()
            env = dict(os.environ)
            for name in ('POCKETDIVE_MODEL_API_KEY','POCKETDIVE_DEEPSEEK_KEY','PD_CI_BYOM_KEY'):
                env.pop(name, None)
            command = [sys.executable,'-B','pocketdive_explore.py',english if lang == 'en' else chinese,
                       '--app',app,'--authorize-sandbox','--provider',provider,
                       '--planner-model','local-qwen' if provider == 'local' else 'ci-user-model',
                       '--planner-url','http://127.0.0.1:8080/v1' if provider == 'local' else gateway['url'],
                       '--output',str(root/uid),*extra]
            before = len(gateway['journal'])
            if provider != 'local':
                env['PD_CI_BYOM_KEY'] = gateway['token']
                env['SSL_CERT_FILE'] = gateway['cert']
                command.extend(['--api-key-env','PD_CI_BYOM_KEY'])
            start = time.monotonic()
            proc = subprocess.run(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, timeout=480)
            (root/(uid+'.log')).write_text(proc.stdout)
            print(proc.stdout, end='', flush=True)
            row.update(exit_code=proc.returncode, seconds=round(time.monotonic()-start,2))
            check(proc.returncode == 0, 'CLI process did not succeed: '+uid)
            result = json.loads((root/uid/'result.json').read_text())
            verify_result(result, expected)
            calls = len(gateway['journal'])-before
            check(calls >= 2 if provider != 'local' else calls == 0, 'BYOM transport not exercised as configured')
            row.update(success=True, target=expected, guarded_inputs=len(result['actions']), byom_calls=calls)
            print(json.dumps(row, ensure_ascii=False), flush=True)
        check(len(summary) == 4 and all(r['success'] for r in summary), 'incomplete acceptance suite')
    finally:
        # A failure or uncertain action ends the whole session, without rerun.
        (root/'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('app', choices=('android','ios'))
    args = parser.parse_args()
    check(os.environ.get('GITHUB_ACTIONS') == 'true' and
          os.environ.get('GITHUB_REF') == 'refs/heads/codex/readonly-explore-cli', 'dedicated cloud test branch required')
    root = Path('cli-evidence')
    root.mkdir(exist_ok=False)
    with byom_gateway(root) as gateway:
        if args.app == 'ios':
            from evals.explore.apple import session
            with session() as phone:
                sid = phone.base.rsplit('/',1)[1]
                run_cases('ios', phone.restart, ['--ios-session',sid], root, gateway)
        else:
            from evals.explore.droid import Droid
            phone = Droid('emulator-5554','com.android.settings')
            check(phone.shell('getprop','ro.kernel.qemu').strip() == '1', 'cloud emulator required')
            def restart():
                phone.shell('am','start','-W','-S','-n','com.android.settings/.Settings', timeout=25)
                time.sleep(4)
                phone.assert_foreground()
            run_cases('android', restart, [], root, gateway)


if __name__ == '__main__':
    main()
