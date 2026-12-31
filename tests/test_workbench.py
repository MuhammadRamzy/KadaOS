import importlib.machinery
import importlib.util
import json
import shlex
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]

def load(name, path):
    spec = importlib.util.spec_from_loader(name, importlib.machinery.SourceFileLoader(name, str(ROOT / path)))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

flow = load('flow', 'config/hypr/scripts/flow.py')
seclab = load('seclab', 'config/security/seclab')
installer = load('installer', 'scripts/install-workbench.py')

class NoDesktopInstall(unittest.TestCase):
    def test_security_tools_install_without_hyprland(self):
        with tempfile.TemporaryDirectory() as d, patch.object(installer, 'HOME', Path(d)), patch.object(installer, 'BACKUP', Path(d) / 'b'):
            installer.main()
            self.assertTrue((Path(d) / '.local/bin/seclab').exists())
            self.assertTrue((Path(d) / '.local/share/security-workbench/actions.json').is_file())
            self.assertFalse((Path(d) / '.config').exists())

class PadControl(unittest.TestCase):
    def test_reused_pid_is_not_ours(self):
        import os
        pad = load('pad', 'config/hypr/scripts/tablet-control.py')
        with tempfile.TemporaryDirectory() as d, patch.object(pad, 'PIDFILE', Path(d) / 'p'):
            pad.PIDFILE.write_text(str(os.getppid()))
            self.assertIsNone(pad.running_pid())

class ParserTests(unittest.TestCase):
    def test_counts_aliases_and_order(self):
        self.assertEqual(flow.parse('open 2 terminals and vscode with chrome'), ['code', 'chrome', 'terminal', 'terminal'])
        self.assertEqual(flow.parse('chrome and a couple of terminals'), ['chrome', 'terminal', 'terminal'])
        self.assertEqual(flow.parse('terminal and terminal'), ['terminal', 'terminal'])

    def test_overlap(self):
        self.assertEqual(flow.parse('vscode and vs code'), ['code', 'code'])

    def test_reject_partial_or_shell_input(self):
        for text in ('chrome and spotify', 'chrome; touch /tmp/pwn', '$(chrome)',
                     '0 terminals', '7 terminals', '-2 terminals', '1.5 terminals',
                     'chrome and 6 terminals', '', 'please', 'decode', 'chrome without terminal'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                flow.parse(text)

    def test_profile_labels_do_not_match_app_search(self):
        for label in flow.PROFILES:
            for app in ('chrome', 'code', 'terminal', 'obsidian', 'firefox', 'files', 'btop', 'slack'):
                self.assertNotIn(app, ('▶ Start: ' + label).lower())
            self.assertTrue(flow.parse('▶ Start: ' + label))

    def test_ai_untrusted_json(self):
        for output in ('["chrome; id"]', '["chrome", {}]', '"chrome"', '[]',
                       '["terminal"]'[:-1], json.dumps(['terminal'] * 7)):
            with patch.object(flow.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, output)), self.assertRaises(ValueError):
                flow.normalize('arbitrary request')

    def test_ai_json_fence(self):
        output = '```json\n["chrome", "terminal"]\n```'
        with patch.object(flow.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, output)):
            self.assertEqual(flow.normalize('browser and shell'), ['chrome', 'terminal'])

class InstallerTests(unittest.TestCase):
    def run_in_home(self, callback):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            conf = home / '.config/hypr/hyprland.conf'
            conf.parent.mkdir(parents=True)
            conf.write_text('bindd = $mod, K, Agents, exec, agent-menu\n')
            with patch.object(installer, 'HOME', home), patch.object(installer, 'BACKUP', home / 'backups'), patch.dict(installer.os.environ, {'HYPRLAND_INSTANCE_SIGNATURE': ''}):
                callback(home, conf)

    def test_install_is_idempotent_and_preserves_config(self):
        def check(home, conf):
            installer.main()
            self.assertIn('bindd = $mod, K, Agents, exec, agent-menu', conf.read_text())
            before = {str(p): p.stat().st_mtime_ns for p in home.rglob('*') if p.is_file()}
            installer.main()
            self.assertEqual(before, {str(p): p.stat().st_mtime_ns for p in home.rglob('*') if p.is_file()})
            self.assertEqual(conf.read_text().count(installer.BIND), 1)
            installed_flow = (home / '.config/hypr/scripts/flow.py').read_text()
            self.assertIn("'.local/bin/seclab'), 'menu'", installed_flow)
        self.run_in_home(check)

    def test_conflict_makes_no_changes(self):
        def check(home, conf):
            conf.write_text(conf.read_text() + 'bindd = $mod, H, Other app, exec, app\n')
            with self.assertRaises(SystemExit): installer.main()
            self.assertFalse((home / '.local').exists())
        self.run_in_home(check)

    def test_symlink_makes_no_changes(self):
        def check(home, conf):
            target = home / 'real.conf'
            conf.rename(target)
            conf.symlink_to(target)
            with self.assertRaises(SystemExit): installer.main()
            self.assertTrue(conf.is_symlink())
            self.assertFalse((home / '.local').exists())
        self.run_in_home(check)

class LaunchTests(unittest.TestCase):
    def test_missing_app_does_not_change_workspace(self):
        with patch.object(flow.shutil, 'which', return_value=None), patch.object(flow, 'ctl') as ctl:
            with self.assertRaises(ValueError): flow.launch(['chrome'])
            ctl.assert_not_called()

    def test_requires_dwindle_layout(self):
        def ctl(*args, **kwargs):
            if args == ('getoption', 'general:layout'): return {'str': 'master'}
        with patch.object(flow.shutil, 'which', return_value='/bin/mock'), patch.object(flow, 'ctl', side_effect=ctl):
            with self.assertRaises(ValueError): flow.launch(['terminal', 'terminal'])

    def test_launches_all_apps_on_empty_workspace_best_effort(self):
        # New model: go to an empty workspace, fire every app with [workspace N silent]; dwindle tiles them.
        # A slow/absent window must NOT abort the rest, so there is no per-window wait or cancel.
        def ctl(*args, **kwargs):
            if args == ('getoption', 'general:layout'): return {'str': 'dwindle'}
            if args == ('activeworkspace',): return {'id': 4}
            if args == ('clients',): return []
        with patch.object(flow.shutil, 'which', return_value='/bin/mock'), \
             patch.object(flow, 'ctl', side_effect=ctl) as mock, \
             patch.object(flow.time, 'sleep'), patch.object(flow.subprocess, 'run'):
            flow.launch(['code', 'terminal', 'terminal'])
            calls = [c.args for c in mock.call_args_list]
            self.assertIn(('dispatch', 'workspace', 'empty'), calls)
            execs = [c for c in calls if c[:2] == ('dispatch', 'exec') and '[workspace 4 silent]' in c[2]]
            self.assertEqual(len(execs), 3)
            # slower apps (code) are launched before the fast terminals
            self.assertIn('code', execs[0][2])

class SecurityTests(unittest.TestCase):
    def test_explicit_args_are_not_shell(self):
        with patch.object(seclab.os, 'execvp') as execute:
            seclab.main(['nmap', '--help', '; touch /tmp/pwn'])
            execute.assert_called_once_with('nmap', ['nmap', '--help', '; touch /tmp/pwn'])

    def test_unknown_tool_rejected(self):
        with self.assertRaises(ValueError): seclab.main(['sh', '-c', 'id'])

    def test_catalogue_unique(self):
        self.assertEqual(len(seclab.BY_NAME), len(seclab.TOOLS))

    def test_scope_matching(self):
        scope = ['10.0.0.0/24', '192.168.1.5', 'lab.example.com']
        ok = ['10.0.0.7', '10.0.0.0/25', '192.168.1.5', 'lab.example.com', 'api.lab.example.com',
              'http://10.0.0.9:8080/login', 'https://www.lab.example.com/']
        bad = ['10.0.1.1', '10.0.0.0/16', '192.168.1.6', 'example.com', 'evillab.example.com',
               'lab.example.com.evil.net', 'http://8.8.8.8/', '', 'http://']
        for t in ok: self.assertTrue(seclab.in_scope(t, scope), t)
        for t in bad: self.assertFalse(seclab.in_scope(t, scope), t)

    def test_engagement_run_refuses_out_of_scope_and_records(self):
        with tempfile.TemporaryDirectory() as d, \
             patch.object(seclab, 'ENG_ROOT', Path(d) / 'eng'), patch.object(seclab, 'ACTIVE', Path(d) / 'state/active'):
            eng = seclab.new_engagement('home lab')
            self.assertEqual(seclab.active(), eng)
            (eng / 'scope.txt').write_text('# comment\n127.0.0.1\n')
            with self.assertRaises(ValueError): seclab.run_recipe('nmap-quick', '127.0.0.2')
            with self.assertRaises(ValueError): seclab.run_recipe('rm-rf', '127.0.0.1')
            with patch.object(seclab.shutil, 'which', return_value='/bin/echo'), \
                 patch.object(seclab, 'build', return_value=['echo', 'scanned']):
                self.assertEqual(seclab.run_recipe('nmap-quick', '127.0.0.1'), 0)
            saved = list((eng / 'scans').glob('*.txt'))
            self.assertEqual(saved[0].read_text(), 'scanned\n')
            self.assertIn('`nmap-quick` on `127.0.0.1` → exit 0', (eng / 'log.md').read_text())

    def test_recipe_argv_pins_dns_names_and_disables_implicit_destinations(self):
        url = "https://lab.example:8443/known/{x}?q=';$(id)"
        scope = ['lab.example', '10.0.0.0/24', 'lab.example=10.0.0.5']
        argv = seclab.build('web-known-route', url, '/x', scope)
        self.assertEqual(argv[:2], ['curl', '-q'])
        self.assertEqual(argv[argv.index('--noproxy') + 1], '*')
        self.assertIn('--globoff', argv)
        self.assertIn('--path-as-is', argv)
        self.assertNotIn('--location', argv)
        self.assertEqual(argv[argv.index('--resolve') + 1], 'lab.example:8443:10.0.0.5')
        self.assertEqual(argv[argv.index('--write-out') + 1], '%{http_code}\n')
        self.assertEqual(argv[-2:], ['--url', url])
        for entries in (scope[:1], scope + ['lab.example=10.0.0.6'], scope + ['lab.example=192.0.2.9']):
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                seclab.build('web-headers', url, '/x', entries)

    def test_typed_endpoints_and_exact_scope(self):
        scope = ['https://lab.example:8443/docs', 'ldap://10.0.0.5:389', 'lab.example=10.0.0.5']
        self.assertTrue(seclab.in_scope(scope[0], scope))
        self.assertFalse(seclab.in_scope('https://lab.example:8443/other', scope))
        self.assertFalse(seclab.in_scope('lab.example', scope))
        self.assertFalse(seclab.in_scope('10.0.0.5', scope))
        for endpoint in ('http://user:pw@lab.example/a', 'http://lab.example:65536',
                         'file:///tmp/a', 'https://lab.example:0', 'https://lab.example/#frag',
                         'https://lab.example\\evil/a', 'https://lab.example/%0a bad', 'https://0x7f000001'):
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                seclab.build('web-headers', endpoint, '/o', scope)
        for recipe, target in [('nmap-quick', scope[0]), ('nmap-quick', '10.0.0.0/24'),
                               ('lan-discover', '10.0.0.0/16'), ('ldap-rootdse', 'ldap://lab.example:389'),
                               ('ldap-rootdse', 'ldap://10.0.0.5/?attrs')]:
            with self.subTest(recipe=recipe, target=target), self.assertRaises(ValueError):
                seclab.build(recipe, target, '/o', scope)
        ldap = seclab.build('ldap-rootdse', 'ldaps://[2001:db8::2]:1636', '/o')
        self.assertEqual(ldap[ldap.index('-H') + 1], 'ldaps://[2001:db8::2]:1636')
        self.assertNotIn('-C', ldap)

    def test_dns_destination_wordpress_route_and_legacy_recipes(self):
        scopes = ['lab.example', 'lab.example=10.0.0.5', '10.0.0.0/24', 'resolver=10.0.0.3']
        for record in ('a', 'mx', 'txt'):
            argv = seclab.build('dns-' + record, 'lab.example', '/o', scopes)
            self.assertEqual(argv[:3], ['dig', '-r', '@10.0.0.3'])
            self.assertIn('+norecurse', argv)
            self.assertEqual(argv[-4:], ['-q', 'lab.example.', '-t', record.upper()])
        with self.assertRaises(ValueError):
            seclab.build('dns-mx', 'lab.example', '/o', scopes[:-1])
        url = 'https://lab.example/wp'
        self.assertEqual(seclab.build('wp-readme-header', url, '/o', scopes)[-1],
                         'https://lab.example/wp/readme.html')
        with self.assertRaises(ValueError):
            seclab.build('wp-readme-header', url, '/o', [url, *scopes[1:]])
        for recipe in ('web-dirs', 'web-nikto', 'nmap-vuln', 'web-fingerprint'):
            self.assertIn('10.0.0.5', ' '.join(seclab.build(recipe, '10.0.0.5', '/o', scopes)))
            with self.assertRaises(ValueError):
                seclab.build(recipe, '10.0.0.0/24', '/o', scopes)
        self.assertEqual(seclab.build('smb-protocols', '10.0.0.5', '/o')[-3:],
                         ['-oA', '/o', '10.0.0.5'])

    def test_first_screen_lists_all_tools_and_actions_without_engagement(self):
        with patch.object(seclab, 'active', return_value=None), \
             patch.object(seclab, 'tool_which', side_effect=lambda name: None if name == 'jadx-gui' else name), \
             patch.object(seclab, '_pick', return_value='') as pick, patch.object(seclab.subprocess, 'Popen') as launch:
            self.assertEqual(seclab.menu(), 0)
            title, rows = pick.call_args.args
            self.assertIn('No engagement', title)
            by_label = {row[0]: row[2] for row in rows}
            for tool in seclab.TOOLS:
                self.assertIn(tool['name'], by_label)
                self.assertIn(tool['description'], by_label[tool['name']])
                for key in tool['actions']:
                    self.assertIn(f"{tool['name']} · {seclab.action_description(key)}", by_label)
            self.assertIn('Missing jadx-gui', by_label['jadx · Open an APK or DEX in the JADX GUI'])
            self.assertEqual(by_label['dig · Read an A record from the scoped lab resolver'], 'Network')
            self.assertLess([r[0] for r in rows].index(seclab.TOOLS[-1]['name']), [r[0] for r in rows].index('nmap · Quick port scan (top 100)'))
            launch.assert_not_called()

    def test_action_without_engagement_and_recipe_without_scope_are_safe_to_cancel(self):
        with patch.object(seclab, 'active', return_value=None), \
             patch.object(seclab, 'engagement_menu', return_value=None) as choose, \
             patch.object(seclab.subprocess, 'Popen') as launch:
            self.assertEqual(seclab.run_action('capture-metadata'), seclab.BACK)
            choose.assert_called_once()
            launch.assert_not_called()
        with tempfile.TemporaryDirectory() as d, patch.object(seclab, 'ENG_ROOT', Path(d) / 'eng'), \
             patch.object(seclab, 'ACTIVE', Path(d) / 'active'):
            eng = seclab.new_engagement('local')
            with patch.object(seclab, '_pick', side_effect=['Add authorized scope…', '10.0.0.5', 'Cancel', seclab.BACK]), \
                 patch.object(seclab.subprocess, 'Popen') as launch:
                self.assertEqual(seclab.recipe_target(eng, 'nmap-quick'), seclab.BACK)
                self.assertEqual(seclab.scope(eng), [])
                launch.assert_not_called()
            with patch('builtins.input', return_value='no'):
                self.assertEqual(seclab.main(['scope', 'add', '10.0.0.5']), 1)
            with patch('builtins.input', return_value='yes'):
                self.assertEqual(seclab.main(['scope', 'add', '10.0.0.5']), 0)
            self.assertEqual(seclab.scope(eng), ['10.0.0.5'])

    def test_review_uses_quoted_argv_and_no_shell_evaluation(self):
        with tempfile.TemporaryDirectory() as d, patch.object(seclab, 'ENG_ROOT', Path(d) / 'eng'), \
             patch.object(seclab, 'ACTIVE', Path(d) / 'active'):
            eng = seclab.new_engagement('local')
            data = eng / 'loot' / "a 'quote'; $(id) {output}.yar"
            data.write_text('small fixture')
            artifact = eng / 'loot' / 'artifact'
            artifact.write_text('sample')
            args = ['_local', 'yara-match', str(data), str(artifact)]
            expected = ['yara', str(data), str(artifact)]
            with patch.object(seclab.subprocess, 'Popen') as launch:
                seclab.terminal(eng, args, expected)
                command = launch.call_args.args[0]
                self.assertEqual(launch.call_args.kwargs['cwd'], eng)
                self.assertNotIn(str(data), command[8])
                self.assertEqual(shlex.split(command[-4]), ['seclab', *args])
                self.assertEqual(json.loads(command[-1]), expected)
            with patch.object(seclab, 'main', return_value=0) as execute:
                self.assertEqual(seclab.approved(shlex.join(['seclab', *args]), json.dumps(expected)), 0)
                execute.assert_called_once_with(args)
                with self.assertRaises(ValueError):
                    seclab.approved('sh -c id', '[]')
            with self.assertRaises(ValueError):
                seclab.local_argv(seclab.ACTIONS['yara-match'], eng, [str(data), '/etc/passwd'])

    def test_scope_change_requires_fresh_review_and_blocks_before_execution(self):
        with tempfile.TemporaryDirectory() as d, patch.object(seclab, 'ENG_ROOT', Path(d) / 'eng'), \
             patch.object(seclab, 'ACTIVE', Path(d) / 'active'):
            eng = seclab.new_engagement('local')
            scope = ['lab.example', '10.0.0.0/24', 'lab.example=10.0.0.5']
            reviewed = seclab.build('web-headers', 'https://lab.example/', '<unique scans/ prefix>', scope)
            seclab.add_scope(eng, [*scope[:2], 'lab.example=10.0.0.6'])
            with patch('builtins.input', return_value='cancel') as confirm, patch.object(seclab, 'run_recipe') as run:
                self.assertEqual(seclab.approved('seclab run web-headers https://lab.example/', json.dumps(reviewed)), 1)
                confirm.assert_called_once()
                run.assert_not_called()
            with patch.dict(seclab.os.environ, {'SECLAB_REVIEW_ENGAGEMENT': str(eng)}):
                seclab.new_engagement('another')
                with self.assertRaisesRegex(ValueError, 'active engagement changed'):
                    seclab.run_recipe('nmap-quick', '10.0.0.5')

if __name__ == '__main__':
    unittest.main()
