import os
import shutil
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from setup import Setup, Terminal


class Walkthrough(unittest.TestCase):
    def setUp(self):
        self.setup = Setup.__new__(Setup)
        self.setup.args = Mock(dry_run=False, yes=False, verbose=False, only=None, plain=False)
        self.setup.failed = []
        self.setup.restored = 0
        self.setup.live = False
        self.setup.fedora = False
        self.setup.flathub_ready = False
        self.setup.ui = Terminal(plain=True)
        self.setup.desktop = 'kde'
        self.setup.done = []
        self.setup.skipped = []
        self.setup.backup = None
        self.setup.backup_file = Mock()

    @patch('builtins.input', side_effect=['', 'n'])
    def test_enter_always_accepts(self, prompt):
        self.assertTrue(self.setup.ask('Apply?'))
        self.assertFalse(self.setup.ask('Apply?'))

    @patch.dict(os.environ)
    @patch('builtins.input', side_effect=AssertionError('Unexpected mode prompt'))
    def test_mode_is_automatic(self, prompt):
        self.setup.args.live = False
        self.setup.args.desktop = 'kde'
        for marker in (None, 'rd.live.image'):
            with patch.object(Setup, 'detect_live', return_value=marker):
                self.assertEqual(Setup(self.setup.args).live, bool(marker))

    def test_kde_setting_repair_and_noop(self):
        self.setup.capture = Mock(side_effect=['false', 'true', 'true'])
        self.setup.run = Mock()
        self.setup.center_krunner()
        self.setup.center_krunner()
        self.setup.run.assert_called_once()
        self.setup.capture = Mock(return_value='false')
        with self.assertRaisesRegex(ValueError, 'did not save'):
            self.setup.center_krunner()

    def test_shortcut_repair_and_noop(self):
        desired = '([([16777250, 0, 0, 0],)],)'
        self.setup.kde_session_call = Mock(side_effect=['(@a(ai) [],)', '()', desired, desired])
        for _ in range(2):
            self.setup.kde_shortcut('org.kde.krunner.desktop', '_launch', 'KRunner', (16777250,))
        writes = [call for call in self.setup.kde_session_call.call_args_list
                  if call.args[2].endswith('setForeignShortcutKeys')]
        self.assertEqual(len(writes), 1)

    @patch('builtins.input', side_effect=[''])
    @patch('setup.shutil.which', return_value='kdeconnect-cli')
    def test_connected_phone_continues(self, which, prompt):
        self.setup.adb_devices = Mock(return_value={'abc': ('Motorola', 'usb')})
        self.setup.available_phones = Mock(return_value={'paired': 'motorola'})
        self.setup.kdeconnect_clipboard = Mock()
        self.setup.wireless_pair = Mock()
        self.setup.install_phone = Mock()
        self.setup.write = Mock()
        self.setup.phone()
        prompt.assert_called_once()
        self.setup.wireless_pair.assert_not_called()
        self.setup.install_phone.assert_called_once_with('abc')
        self.setup.kdeconnect_clipboard.assert_called_once_with('paired')

    def test_adb_filters_and_deduplicates(self):
        self.setup.capture = Mock(side_effect=[
            'List of devices attached\nusb device\nwifi device\nother unauthorized\nx offline\nemulator-5554 device',
            'abc', 'Motorola', 'abc', 'Motorola'])
        self.assertEqual(self.setup.adb_devices(), {'abc': ('Motorola', 'wifi')})

    @unittest.skipUnless(shutil.which('kwriteconfig6') and shutil.which('kreadconfig6'), 'KDE tools required')
    def test_real_krunner_repair_in_temporary_config(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, XDG_CONFIG_HOME=directory):
            path = Path(directory) / 'krunnerrc'
            path.write_text('[General]\nFreeFloating=false\nOther=preserved\n')
            self.setup.center_krunner()
            self.setup.center_krunner()
            self.assertEqual(self.setup.restored, 1)
            self.assertIn('Other=preserved', path.read_text())
            self.assertIn('FreeFloating=true', path.read_text())

    def test_working_reader_does_not_download(self):
        with tempfile.TemporaryDirectory() as directory, patch('setup.DATA', Path(directory)), patch('setup.CONFIG', Path(directory)), patch.dict(os.environ, XDG_SESSION_TYPE='wayland', XDG_CURRENT_DESKTOP='KDE'):
            for name in ('plasma-read-aloud/piper/bin/python', 'plasma-read-aloud/voices/en_GB-alba-medium.onnx',
                         'plasma-read-aloud/voices/en_GB-alba-medium.onnx.json', 'plasma/plasmoids/org.kde.plasma.readaloud/metadata.json',
                         'kwin/scripts/plasma-read-aloud/metadata.json'):
                path = Path(directory) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            settings = Path(directory) / 'plasma-read-aloud/settings.json'
            settings.write_text('{"rate": 1.2, "voice": "en_GB-alba-medium"}')
            self.setup.run = Mock()
            self.setup.verify_reader = Mock()
            self.setup.read_aloud()
            self.setup.verify_reader.assert_called_once()
            self.setup.run.assert_not_called()

    def test_monitor_registers_missing_live_binding_and_rechecks(self):
        empty = '(@a(ssssssaiai) [],)'
        registered = ("([('_launch', 'Switch Dell Monitor Input', 'dell-monitor-input-toggle.desktop', "
                      "'Switch Dell Monitor Input', 'default', 'Default Context', [150994992], @ai [])],)")
        self.setup.run = Mock()
        self.setup.kde_session_call = Mock(side_effect=[empty, '()', '()', registered, registered])
        self.setup.kde_monitor_shortcut()
        self.setup.kde_monitor_shortcut()
        self.setup.run.assert_called_once()
        calls = self.setup.kde_session_call.call_args_list
        self.assertTrue(calls[1].args[2].endswith('.doRegister'))
        self.assertTrue(calls[2].args[2].endswith('.setShortcutKeys'))
        self.assertEqual(calls[2].args[-2:], ('[([150994992, 0, 0, 0],)]', '6'))
        self.assertEqual(self.setup.restored, 1)

    def test_monitor_reports_unregistered_shortcut(self):
        self.setup.run = Mock()
        self.setup.kde_session_call = Mock(return_value='(@a(ssssssaiai) [],)')
        with self.assertRaisesRegex(ValueError, 'did not activate'):
            self.setup.kde_monitor_shortcut()

    def test_monitor_keeps_unrelated_binding(self):
        self.setup.run = Mock()
        self.setup.kde_session_call = Mock(return_value="([('action', 'name', 'other', 'Other', 'default', '', [150994992], @ai [])],)")
        with self.assertRaisesRegex(ValueError, 'already assigned'):
            self.setup.kde_monitor_shortcut()
        self.setup.run.assert_not_called()

    def test_dell_detection(self):
        detect = """Display 1
   Mfg id: DEL - Dell Inc.
   Model: DELL P2725H
   Serial number: abc
   DRM_connector: card1-DP-1
Display 2
   Mfg id: DEL - Dell Inc.
   Model: DELL E
   Serial number: def
Display 3
   Mfg id: OTHER
   Serial number: ghi
Invalid display
   Mfg id: DEL - Dell Inc.
   Serial number: jkl
"""
        supported = ' Feature: 60 (Input Source)\n   Values:\n    0f: DisplayPort-1\n    11: HDMI-1\n Feature: 87'
        unsupported = ' Feature: 60 (Input Source)\n    0f: DisplayPort-1\n Feature: 87\n    11: other'
        self.setup.ddc = Mock(side_effect=[detect, supported, 'VCP 60 SNC x0f\n', unsupported])
        choices = self.setup.dell_monitors()
        self.assertEqual(choices, [('abc', 'DELL P2725H · DP-1 · DisplayPort')])
        with patch('builtins.input', side_effect=AssertionError('Unexpected prompt')):
            self.assertEqual(self.setup.choose_monitor(choices), choices[0])
        self.assertEqual(self.setup.ddc.call_count, 4)

    def test_no_compatible_monitor_leaves_settings_alone(self):
        self.setup.dell_monitors = Mock(return_value=[])
        self.setup.write = Mock()
        self.setup.kwrite = Mock()
        with patch('setup.shutil.which', return_value='ddcutil'):
            self.setup.dell()
        self.setup.write.assert_not_called()
        self.setup.kwrite.assert_not_called()
        self.assertTrue(self.setup.stage_skipped)

    def test_monitor_choice_reuses_saved_display(self):
        choices = [('abc', 'Dell · DP-1'), ('def', 'Dell · DP-2')]
        with tempfile.TemporaryDirectory() as directory, patch('setup.CONFIG', Path(directory)):
            self.setup.args.yes = True
            with self.assertRaisesRegex(ValueError, 'Multiple'):
                self.setup.choose_monitor(choices)
            (Path(directory) / 'z0-os').mkdir()
            (Path(directory) / 'z0-os/dell-monitor-serial').write_text('def\n')
            self.assertEqual(self.setup.choose_monitor(choices), choices[1])
            self.setup.args.yes = False
            self.assertEqual(self.setup.choose_monitor(choices), choices[1])
            self.setup.args.only = ['monitor']
            with patch('setup.sys.stdin.isatty', return_value=False), patch('builtins.input', return_value='1'):
                self.assertEqual(self.setup.choose_monitor(choices), choices[0])

    def test_monitor_arrow_keys(self):
        import pty
        import termios
        from io import StringIO

        choices = [('abc', 'Dell · DP-1'), ('def', 'Dell · DP-2')]
        for keys, expected in [(b'\x1b[B\r', choices[1]), (b'\x1b[B\x1b[A\r', choices[0]), (b's', None)]:
            master, slave = pty.openpty()
            self.addCleanup(os.close, master)
            self.addCleanup(os.close, slave)
            original = termios.tcgetattr(slave)
            output = StringIO()
            output.isatty = lambda: True
            real_setcbreak = __import__('tty').setcbreak

            def send_keys(fd):
                real_setcbreak(fd)
                os.write(master, keys)

            with os.fdopen(slave, 'r', closefd=False) as terminal, patch('setup.sys.stdin', terminal), \
                    patch('setup.sys.stdout', output), patch('tty.setcbreak', send_keys), \
                    patch('setup.CONFIG', Path('/nonexistent')), patch.dict(os.environ, TERM='xterm'):
                self.assertEqual(self.setup.choose_monitor(choices), expected)
            self.assertEqual(termios.tcgetattr(slave), original)
            self.assertIn('Dell · DP-2', output.getvalue())

    def test_checklist(self):
        choices = [('A', None), ('B', None), ('C', None)]
        with patch('builtins.input', side_effect=['none', '4', '1, 3', '']):
            self.assertEqual(self.setup.select_apps(choices), choices[::2])

    def test_stages(self):
        self.setup.stage = Mock()
        self.setup.execute()
        stages = self.setup.stage.call_args_list
        self.assertIn('Accessibility', stages[0].args[0])
        self.assertEqual([call.kwargs['automatic'] for call in stages], [True, True, True, False, True])
        self.assertIn('Choose software', stages[-1].args[0])
        self.setup.step = Mock()
        stages[0].args[1]()
        stages[1].args[1]()
        self.assertEqual([c.args[1] for c in self.setup.step.call_args_list],
                         [self.setup.accessibility, self.setup.hot_corners, self.setup.read_aloud,
                          self.setup.appearance, self.setup.shortcuts, self.setup.terminal])
        self.setup.stage.reset_mock()
        self.setup.live = True
        self.setup.execute()
        self.setup.stage.assert_called_once()
        self.assertTrue(self.setup.stage.call_args.kwargs['automatic'])

    def test_meta_binding(self):
        self.setup.backup_file = Mock()
        self.setup.kde_shortcut = Mock()
        self.setup.shortcuts()
        calls = self.setup.kde_shortcut.call_args_list
        self.assertEqual(calls[0].args[-1], ())
        self.assertEqual(calls[2].args[:2], ('org.kde.krunner.desktop', '_launch'))
        self.assertIn(16777250, calls[2].args[-1])

    def test_conflict(self):
        self.setup.kde_session_call = Mock(return_value='(@a(ai) [],)')
        with self.assertRaisesRegex(ValueError, 'no shortcut'):
            self.setup.kde_shortcut('kwin', 'test', 'Test', (123,))

    @patch.dict(os.environ, XDG_SESSION_TYPE='wayland', XDG_CURRENT_DESKTOP='KDE')
    def test_reader_order(self):
        self.setup.manager = 'dnf'
        self.setup.write = Mock()
        self.setup.run = Mock(return_value=None)
        self.setup.kde_shortcut = Mock()
        with patch('setup.shutil.which', return_value='/usr/bin/python3.14'), patch('setup.CONFIG', Path('/nonexistent')), patch('setup.DATA', Path('/nonexistent')):
            self.setup.read_aloud()
        calls = [call.args for call in self.setup.run.call_args_list]
        self.assertIn('gtk4-layer-shell', calls[0])
        self.assertEqual([call[0] for call in calls], ['sudo', 'curl', 'tar', 'bash', 'systemctl', 'gdbus'])
        self.assertIn('--with-piper', calls[3])
        self.setup.kde_shortcut.assert_called_once()

    def test_phone_preparation_first(self):
        self.setup.args.only = ['phone']
        self.setup.args.dry_run = True
        self.setup.phone = Mock()
        self.setup.execute()
        self.setup.phone.assert_called_once()
        self.setup.args.dry_run = False
        self.setup.ask = Mock(return_value=False)
        self.setup.execute()
        self.setup.phone.assert_called_once()

    @patch('setup.shutil.which', return_value='qrencode')
    @patch('setup.secrets.token_hex', side_effect=['scan', 'secret'])
    @patch('setup.subprocess.run')
    @patch('builtins.input', side_effect=[''])
    def test_qr_pair(self, prompt, run, token, which):
        self.setup.capture = Mock(return_value='studio-scan _adb-tls-pairing._tcp. 192.0.2.1:1234')
        run.return_value = Mock(returncode=0, stdout='Enter pairing code: Successfully paired', stderr='')
        with patch('getpass.getpass') as code:
            self.assertTrue(self.setup.wireless_pair())
            code.assert_not_called()
        self.assertEqual(run.call_args.args[0], ['adb', 'pair', '192.0.2.1:1234'])
        self.assertTrue(run.call_args.kwargs['capture_output'])
        self.assertEqual(run.call_args.kwargs['input'], 'secret\n')

    @patch('setup.shutil.which', return_value='qrencode')
    @patch('builtins.input', side_effect=['m', '192.0.2.1:5678'])
    @patch('getpass.getpass', return_value='012345')
    def test_manual_pair(self, code, prompt, which):
        self.setup.qr_pair = Mock()
        self.setup.adb_pair = Mock()
        self.assertTrue(self.setup.wireless_pair())
        self.setup.qr_pair.assert_not_called()
        self.setup.adb_pair.assert_called_once_with('192.0.2.1:5678', '012345')

    @patch('setup.shutil.which', return_value='qrencode')
    @patch('setup.subprocess.run')
    @patch('setup.select.select', return_value=([True], [], []))
    @patch('builtins.input', side_effect=['', 'b', 's'])
    def test_leave_scan(self, prompt, select, run, which):
        self.setup.capture = Mock(return_value='')
        self.assertFalse(self.setup.wireless_pair())
        self.assertEqual(run.call_count, 1)

    def test_center_krunner(self):
        self.setup.kwrite = Mock()
        self.setup.capture = Mock(return_value='true')
        self.setup.center_krunner()
        self.setup.kwrite.assert_called_once_with('krunnerrc', 'General', 'FreeFloating', 'true', notify=True)

    def test_failed_volta_blocks_cli_installs(self):
        self.setup.volta_runtime = Mock(side_effect=ValueError('runtime failed'))
        self.setup.args.only = ['development']
        self.setup.ask = Mock(return_value=False)
        self.setup.run = Mock()
        with patch('builtins.input', side_effect=['none', '3', '']):
            self.setup.applications()
        self.setup.run.assert_not_called()
        self.assertEqual(self.setup.failed[0][1], 'runtime failed')
        self.assertIn('Volta', self.setup.failed[1][1])

    def test_only_phone_and_software_prompt(self):
        self.setup.manager = 'dnf'
        for name in ('accessibility', 'hot_corners', 'read_aloud', 'appearance', 'shortcuts',
                     'terminal', 'dell', 'setup_phone'):
            setattr(self.setup, name, Mock())
        with patch('builtins.input', side_effect=['n', 'none', '']) as prompt:
            self.assertEqual(self.setup.execute(), 0)
        self.assertEqual(prompt.call_count, 3)
        self.assertIn('Android phone', prompt.call_args_list[0].args[0])
        self.setup.setup_phone.assert_not_called()
        self.setup.dell.assert_called_once()
        self.setup.hot_corners.assert_called_once()

    @unittest.skipUnless(shutil.which('kwriteconfig6') and shutil.which('kreadconfig6'), 'KDE tools required')
    def test_hot_corners_keep_side_edges_and_reload_effects(self):
        self.setup.kde_reload = Mock()
        self.setup.kde_session_call = Mock()
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, XDG_CONFIG_HOME=directory):
            path = Path(directory) / 'kwinrc'
            path.write_text('[Effect-overview]\nGridBorderActivate=7,2\nTouchBorderActivate=6\n'
                            '[Effect-windowview]\nBorderActivateAll=1,3,5,7\n')
            self.setup.hot_corners()
            changed = self.setup.restored
            self.setup.hot_corners()
            self.assertEqual(self.setup.restored, changed)
            config = path.read_text()
            self.assertIn('\nBorderActivate=\n', config)
            self.assertIn('GridBorderActivate=2\n', config)
            self.assertIn('TouchBorderActivate=6\n', config)
            self.assertIn('BorderActivateAll=\n', config)
            self.assertIn('TopLeft=None', config)
            self.assertEqual([call.args[-1] for call in self.setup.kde_session_call.call_args_list],
                             ['overview', 'windowview'] * 2)

    @patch.dict(os.environ)
    def test_development_uses_volta_only(self):
        self.setup.args.dry_run = True
        self.setup.manager = 'dnf'
        self.setup.run = Mock()
        self.setup.write = Mock()
        self.setup.args.only = ['development']
        self.setup.applications()
        commands = [tuple(map(str, call.args)) for call in self.setup.run.call_args_list]
        self.assertFalse(any('docker' in ' '.join(cmd) or cmd[0] == 'npm' for cmd in commands))
        installs = [cmd[2] for cmd in commands if cmd[0].endswith('/volta') and cmd[1] == 'install']
        self.assertEqual(installs[:4], ['node', 'npm', 'pnpm', '@openai/codex'])

    def test_plain_terminal_output(self):
        from contextlib import redirect_stdout
        from io import StringIO
        output = StringIO()
        with redirect_stdout(output):
            self.setup.ui.banner('kde', False, False)
            self.setup.ui.section('Software', 1, 2)
            self.setup.ui.queue_item(1, 2, 'Test')
            self.setup.ui.summary('1 complete', False)
        self.assertNotIn('\033', output.getvalue())
        self.assertIn('[1/2] Software', output.getvalue())

    def test_interactive_checklist_navigation(self):
        import terminal_ui
        if not terminal_ui.curses:
            self.skipTest('curses unavailable')
        curses = terminal_ui.curses
        screen = Mock()
        screen.getmaxyx.return_value = (10, 44)
        choices = [(name, None) for name in ('Chrome', 'Bitwarden', 'Docker', 'Git', 'Wrangler')]
        groups = {1: 'Desktop apps', 4: 'Developer tools'}
        with patch.object(curses, 'curs_set'):
            for keys, expected in [
                    (['n', curses.KEY_DOWN, ' ', '\n'], {2}),
                    (['n', curses.KEY_END, ' ', curses.KEY_UP, ' ', '\n'], {4, 5}),
                    (['n', '/', 'g', 'i', 't', '\n', ' ', '\x1b', '\n'], {4}),
                    (['a', '\n'], {1, 2, 3, 4, 5}),
                    (['n', '\n'], set())]:
                screen.get_wch.side_effect = keys
                confirmed, picked = self.setup.ui._choose(screen, choices, set(), groups)
                self.assertTrue(confirmed)
                self.assertEqual(picked, expected)
            screen.getmaxyx.side_effect = [(12, 50), (8, 30)]
            screen.get_wch.side_effect = [' ']
            self.assertEqual(self.setup.ui._choose(screen, choices, set(), groups), (False, {1}))

    def test_codec_selection_adds_free_repository_first(self):
        self.setup.args.only = ['applications']
        self.setup.fedora = True
        self.setup.manager = 'dnf'
        self.setup.run_queue = Mock()
        with patch('builtins.input', side_effect=['none', '4', '']):
            self.setup.applications()
        queue = self.setup.run_queue.call_args.args[0]
        self.assertEqual([name for name, _ in queue],
                         ['RPM Fusion Free', 'Multimedia codecs · GStreamer and FFmpeg'])

    def test_fedora_release_and_enabled_repos(self):
        self.setup.run = Mock(side_effect=AssertionError('Unexpected repo change'))
        self.setup.packages = Mock()
        self.setup.rpm_installed = Mock(return_value=False)
        self.setup.capture = Mock(return_value='rpmfusion-free Free\nrpmfusion-free-updates Updates')
        with patch('setup.platform.freedesktop_os_release', return_value={'VERSION_ID': '45'}):
            self.setup.rpm_fusion('free')
            self.setup.packages.assert_called_once_with(
                'https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-45.noarch.rpm')
            self.setup.rpm_installed.return_value = True
            self.setup.rpm_fusion('free')
            self.setup.packages.assert_called_once()

    def test_codec_setup_keeps_existing_full_ffmpeg(self):
        self.setup.packages = Mock()
        self.setup.rpm_installed = Mock(side_effect=lambda name: name == 'ffmpeg-libs')
        self.setup.run = Mock()
        self.setup.codecs()
        self.assertNotIn('libavcodec-freeworld', self.setup.packages.call_args.args)
        self.assertIn('gstreamer1-plugins-ugly', self.setup.packages.call_args.args)

    def test_flathub_only_configured_once(self):
        self.setup.run = Mock()
        self.setup.capture = Mock(return_value='flathub')
        with patch('setup.shutil.which', return_value='/bin/flatpak'):
            self.setup.flathub()
            self.setup.flatpak('com.example.App')
        self.assertEqual([c.args[1] for c in self.setup.run.call_args_list],
                         ['remote-add', 'remote-modify', 'install'])

    def test_offline_saved_phone_can_restore_desktop(self):
        self.setup.adb_devices = Mock(return_value={})
        self.setup.install_phone = Mock()
        self.setup.wireless_pair = Mock()
        with tempfile.TemporaryDirectory() as tmp, patch('setup.CONFIG', Path(tmp)), patch('builtins.input', return_value=''):
            settings = Path(tmp) / 'phone-runner/settings.json'
            settings.parent.mkdir()
            settings.write_text('{"serial":"test123"}')
            self.setup.phone()
        self.setup.install_phone.assert_called_once_with('test123')
        self.setup.wireless_pair.assert_not_called()

    def test_queue_continues_after_failure(self):
        from contextlib import redirect_stdout
        from io import StringIO
        output = StringIO()
        with redirect_stdout(output):
            pending = self.setup.run_queue([('First', Mock(side_effect=ValueError('unavailable'))),
                                            ('Second', lambda: print('installed second'))])
        self.assertTrue(pending)
        self.assertIn('installed second', output.getvalue())
        self.assertIn('1 completed · 1 pending', output.getvalue())

    def test_enter_runs_in_current_terminal(self):
        self.setup.manager = 'dnf'
        self.setup.args.only = ['applications']
        install = Mock()
        self.setup.desktop_apps = Mock(return_value=[('Example', install)])
        with patch('builtins.input', side_effect=['']) as prompt:
            self.setup.applications()
        prompt.assert_called_once()
        install.assert_called_once()


if __name__ == '__main__':
    unittest.main()
