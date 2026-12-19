"""Guided personal Linux workstation setup."""
import argparse
import ast
import json
import os
import platform
from pathlib import Path
import re
import runpy
import secrets
import select
import shlex
import shutil
import tarfile
import subprocess
import sys
import tempfile
import time

from terminal_ui import Terminal

ROOT = Path(__file__).resolve().parents[1]
HOME = Path.home()
CONFIG = Path(os.environ.get('XDG_CONFIG_HOME', HOME / '.config'))
DATA = Path(os.environ.get('XDG_DATA_HOME', HOME / '.local/share'))
STATE = Path(os.environ.get('XDG_STATE_HOME', HOME / '.local/state')) / 'z0-os'
KDE = ROOT / 'kde/payload'
GNOME = ROOT / 'gnome/payload'


class Setup:
    def __init__(self, args):
        self.args = args
        self.desktop = args.desktop or self.detect_desktop()
        self.live = args.live or bool(self.detect_live())
        self.manager = next((name for name in ('dnf', 'apt-get', 'pacman', 'zypper') if shutil.which(name)), None)
        self.failed = []
        self.done = []
        self.skipped = []
        self.backup = None
        self.ui = Terminal(args.plain)
        self.fonts_ready = False
        self.fedora = self.manager == 'dnf' and platform.freedesktop_os_release().get('ID') == 'fedora'
        self.flathub_ready = False
        self.restored = 0
        os.environ['PATH'] = os.pathsep.join([str(HOME / '.volta/bin'), str(HOME / '.local/bin'), str(HOME / 'Android/Sdk/platform-tools'), os.environ.get('PATH', '')])

    @staticmethod
    def detect_live():
        # Runtime mount points used by dracut, Debian live-boot, Casper and Archiso.
        markers = (
            '/run/initramfs/live', '/run/initramfs/livedev',
            '/run/live/medium', '/lib/live/mount/medium',
            '/run/casper', '/cdrom/casper/filesystem.squashfs',
            '/run/archiso/bootmnt', '/run/miso/bootmnt',
        )
        for marker in markers:
            if Path(marker).exists():
                return marker
        try:
            options = Path('/proc/cmdline').read_text().split()
        except OSError:
            return None
        for option in options:
            if (option in ('rd.live.image', 'rd.live.image=1', 'boot=live', 'boot=casper')
                    or option.startswith(('root=live:', 'archisobasedir=', 'archisodevice=', 'misobasedir='))):
                return option
        return None

    @staticmethod
    def detect_desktop():
        desktop = os.environ.get('XDG_CURRENT_DESKTOP', '').upper().split(':')
        if 'GNOME' in desktop:
            return 'gnome'
        if 'KDE' in desktop:
            return 'kde'
        return 'other'

    def ask(self, text):
        if self.args.dry_run or self.args.yes:
            return True
        while True:
            answer = input(f'{text} [Enter = yes / n = no] ').strip().lower()
            if answer in ('', 'y', 'yes', 'n', 'no'):
                return answer not in ('n', 'no')
            print('  Press Enter for yes or type n for no.')

    @staticmethod
    def required(text):
        while True:
            value = input(f'{text} [s = skip] ').strip()
            if value:
                return '' if value.lower() == 's' else value
            print('  Enter a value or type s to skip.')

    def run(self, *command, check=True, **kwargs):
        command = [str(arg) for arg in command]
        if self.live and Path(command[0]).name == 'sudo':
            raise ValueError('Administrator commands are deferred in live-session mode')
        if self.args.verbose:
            print('  $', shlex.join(command), flush=True)
        if self.args.dry_run:
            return None
        return subprocess.run(command, check=check, **kwargs)

    def capture(self, *command, cwd=None):
        return subprocess.run([str(item) for item in command], check=True, text=True, capture_output=True, timeout=15, cwd=cwd).stdout.strip()

    def stage(self, name, action, description="", automatic=True):
        if description:
            print(f'  {description}')
        if not automatic and not self.ask('Connect an Android phone?'):
            self.ui.message('Skipped', 'skip')
            self.skipped.append(name)
            return
        before = self.restored
        self.stage_skipped = False
        if self.step(name, action, heading=True) and not self.stage_skipped:
            self.done.append(name)
            if not self.args.dry_run and action != self.applications:
                changed = self.restored - before
                result = f'Restored and verified {changed} setting{"s" if changed != 1 else ""}' if changed else 'Done'
                self.ui.message(result, 'ok')
        elif self.stage_skipped:
            self.skipped.append(name)

    def step(self, name, action, heading=False):
        before = len(self.failed)
        if not heading:
            self.ui.message(name)
        try:
            action()
        except BrokenPipeError:
            raise
        except (OSError, ValueError, subprocess.SubprocessError, tarfile.TarError) as error:
            self.failed.append((name, str(error)))
            self.ui.message(f'Needs attention · {name} — {error}', 'warn')
        if len(self.failed) != before:
            return False
        return True

    def backup_file(self, path):
        if self.args.dry_run:
            return
        if self.backup is None:
            directory = STATE / 'backups'
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            self.backup = Path(tempfile.mkdtemp(prefix='walkthrough-', dir=directory))
        label = str(path).lstrip('/')
        target = self.backup / 'files' / label
        if not target.exists() and path.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)

    def write(self, path, content):
        if self.args.verbose:
            print(f'  Write {path}')
        if self.args.dry_run:
            return
        payload = content.encode() if isinstance(content, str) else content
        if path.is_file() and path.read_bytes() == payload:
            return
        self.backup_file(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
            file.write(payload)
            pending = Path(file.name)
        try:
            pending.chmod(path.stat().st_mode & 0o777 if path.is_file() else 0o644)
            pending.replace(path)
            if path.read_bytes() != payload:
                raise ValueError(f'Could not verify {path}')
        finally:
            pending.unlink(missing_ok=True)

    def copy(self, source, destination):
        self.write(destination, source.read_bytes())

    def gset(self, schema, key, value):
        if not self.args.dry_run:
            previous = self.capture('gsettings', 'get', schema, key)
            if previous == value:
                return
            if self.backup is None:
                self.backup_file(CONFIG / 'dconf/user')
            with (self.backup / 'gsettings.jsonl').open('a') as file:
                file.write(json.dumps([schema, key, previous]) + '\n')
        self.run('gsettings', 'set', schema, key, value)
        if not self.args.dry_run:
            if self.capture('gsettings', 'get', schema, key) != value:
                raise ValueError(f'{schema} did not save {key}')
            self.restored += 1

    @staticmethod
    def kde_key(filename, group, key):
        args = ['--file', filename]
        for component in group.split(']['):
            args.extend(['--group', component])
        return [*args, '--key', key]

    def kwrite(self, filename, group, key, value, notify=False):
        args = self.kde_key(filename, group, key)
        read_args = [*args, '--default', '__unset__']
        if not self.args.dry_run and self.capture('kreadconfig6', *read_args) == value:
            return
        self.backup_file(CONFIG / filename)
        self.run('kwriteconfig6', *(['--notify'] if notify else []), *args, value)
        if not self.args.dry_run:
            if self.capture('kreadconfig6', *read_args) != value:
                raise ValueError(f'{filename} did not save {group} / {key}')
            self.restored += 1

    def color_scheme(self, scheme, force=False):
        args = self.kde_key('kdeglobals', 'General', 'ColorScheme')
        if not self.args.dry_run and not force:
            current = self.capture('kreadconfig6', *args)
            if current == scheme or (scheme == 'BreezeDark' and current == 'Z0Monochrome' and not self.live):
                return
        self.run('plasma-apply-colorscheme', scheme)
        if not self.args.dry_run and self.capture('kreadconfig6', *args) != scheme:
            raise ValueError(f'Plasma did not save {scheme}')

    def kde_reload(self, check=False):
        if shutil.which('qdbus6') or self.args.dry_run:
            self.run('qdbus6', 'org.kde.KWin', '/KWin', 'reconfigure', check=check, stdout=subprocess.DEVNULL)
        elif shutil.which('gdbus'):
            self.run('gdbus', 'call', '--session', '--dest', 'org.kde.KWin', '--object-path', '/KWin', '--method', 'org.kde.KWin.reconfigure', check=check, stdout=subprocess.DEVNULL)
        elif check:
            raise ValueError('Cannot apply KWin settings to this session: qdbus6 or gdbus is required.')

    def kde_session_call(self, service, path, method, *arguments):
        result = self.run('gdbus', 'call', '--session', '--dest', service,
                          '--object-path', path, '--method', method, *arguments,
                          text=True, stdout=subprocess.PIPE, timeout=15)
        return result.stdout.strip() if result is not None else None

    def packages(self, *names):
        if not names:
            return
        if self.live:
            raise ValueError('System packages deferred in live-session mode: ' + ', '.join(names))
        if not self.manager:
            raise ValueError('No supported package manager found: ' + ', '.join(names))
        actions = {'dnf': ['install', '-y'], 'apt-get': ['install', '-y'], 'pacman': ['-S', '--needed', '--noconfirm'], 'zypper': ['--non-interactive', 'install']}
        self.run('sudo', self.manager, *actions[self.manager], *names)

    def accessibility(self):
        if self.desktop == 'gnome':
            self.gset('org.gnome.desktop.interface', 'color-scheme', "'prefer-dark'")
            schema = 'org.gnome.desktop.a11y.magnifier'
            for key, value in {'mouse-tracking': 'push', 'caret-tracking': 'none', 'focus-tracking': 'none'}.items():
                self.gset(schema, key, repr(value))
            keys = 'org.gnome.settings-daemon.plugins.media-keys'
            for key, value in {'magnifier': 'Multiply', 'magnifier-zoom-in': 'Add', 'magnifier-zoom-out': 'Subtract'}.items():
                self.gset(keys, key, f"['<Super>KP_{value}']")
        elif self.desktop == 'kde':
            self.step('Magnifier settings', self.kde_magnifier)
            self.step('Magnifier shortcuts', self.kde_magnifier_shortcuts)
            self.step('Dark mode', lambda: self.color_scheme('BreezeDark'))
        else:
            print('  No magnifier adapter for this desktop yet.')

    def kde_magnifier(self):
        self.kwrite('kwinrc', 'Effect-zoom', 'MouseTracking', '2')
        self.kwrite('kwinrc', 'Effect-zoom', 'ZoomFactor', '1.5')
        self.kwrite('kwinrc', 'Plugins', 'zoomEnabled', 'true')
        def effect_call(method):
            return self.kde_session_call('org.kde.KWin', '/Effects',
                                         f'org.kde.kwin.Effects.{method}', 'zoom')

        loaded = effect_call('isEffectLoaded')
        if loaded != '(true,)':
            # Only load if necessary; keep an existing magnified view active.
            if effect_call('loadEffect') != '(true,)' and not self.args.dry_run:
                raise ValueError('KWin could not load the Zoom effect.')
        # This reparses kwinrc and reloads the running effect, as System Settings does.
        effect_call('reconfigureEffect')
        information = effect_call('supportInformation')
        if not self.args.dry_run:
            properties = dict(line.split(': ', 1) for line in ast.literal_eval(information)[0].splitlines()
                              if ': ' in line)
            if properties.get('mouseTracking') != '2' or properties.get('zoomFactor') != '1.5':
                raise ValueError('KWin did not report the requested Push tracking and 1.5x zoom increment.')
            print('  Verified Push tracking and 1.5x zoom increment in the running KWin effect.')

    def kde_magnifier_shortcuts(self):
        # Qt::MetaModifier and Qt::KeypadModifier, combined with the Qt key value.
        meta = 0x10000000
        keypad = 0x20000000
        bindings = (
            ('view_zoom_in', 'Zoom In', (meta | ord('='), meta | keypad | ord('+'))),
            ('view_zoom_out', 'Zoom Out', (meta | keypad | ord('-'),)),
            ('view_actual_size', 'Zoom to Actual Size', (meta | ord('0'),)),
        )
        for action, label, keys in bindings:
            self.step(label, lambda action=action, label=label, keys=keys:
                      self.kde_shortcut('kwin', action, label, keys), heading=not self.args.verbose)

    def kde_shortcut(self, component, action, label, keys):
        action_id = repr([component, action, 'KWin' if component == 'kwin' else component, label])
        # D-Bus marshals each Qt key sequence as a struct containing four integers.
        sequences = [([key, 0, 0, 0],) for key in keys]
        destination = ('org.kde.kglobalaccel', '/kglobalaccel')

        def matches():
            active = self.kde_session_call(*destination, 'org.kde.KGlobalAccel.shortcutKeys', action_id)
            if self.args.dry_run:
                return True
            try:
                registered = [] if active == '(@a(ai) [],)' else ast.literal_eval(active)[0]
                return {tuple(sequence[0]) for sequence in registered} == {tuple(sequence[0]) for sequence in sequences}
            except (SyntaxError, ValueError, IndexError, TypeError) as error:
                raise ValueError(f'{label} returned an unexpected KDE response') from error

        if not self.args.dry_run and matches():
            return
        self.backup_file(CONFIG / 'kglobalshortcutsrc')
        self.kde_session_call(*destination, 'org.kde.KGlobalAccel.setForeignShortcutKeys',
                              action_id, repr(sequences))
        if not matches():
            raise ValueError(f'{label} has no shortcut matching your preference. Check conflicting shortcuts.')

        if not self.args.dry_run:
            self.restored += 1

    def verify_reader(self):
        self.run('systemctl', '--user', 'is-active', '--quiet', 'plasma-read-aloud.service')
        self.kde_session_call('org.kde.PlasmaReadAloud', '/PlasmaReadAloud',
                              'org.kde.PlasmaReadAloud.Status')
        self.kde_shortcut('kwin', 'Read Aloud: Read aloud', 'Read Aloud: Read aloud', (0x05000000,))

    def read_aloud(self):
        if not self.args.dry_run and (os.getenv('XDG_SESSION_TYPE') != 'wayland'
                                      or 'KDE' not in os.getenv('XDG_CURRENT_DESKTOP', '')):
            raise ValueError('Run --only accessibility inside Plasma Wayland.')
        settings = CONFIG / 'plasma-read-aloud/settings.json'
        try:
            saved = json.loads(settings.read_text()) if settings.is_file() else {}
        except json.JSONDecodeError:
            saved = {}
        values = dict(saved) if isinstance(saved, dict) else {}
        values.update(rate=1.2, voice='en_GB-alba-medium')
        if values != saved:
            self.write(settings, json.dumps(values, indent=2) + '\n')
        reader = DATA / 'plasma-read-aloud'
        assets = [reader / 'piper/bin/python', reader / 'voices/en_GB-alba-medium.onnx',
                  reader / 'voices/en_GB-alba-medium.onnx.json',
                  DATA / 'plasma/plasmoids/org.kde.plasma.readaloud/metadata.json',
                  DATA / 'kwin/scripts/plasma-read-aloud/metadata.json']
        if not self.args.dry_run and all(asset.is_file() for asset in assets):
            try:
                if values != saved:
                    self.run('systemctl', '--user', 'restart', 'plasma-read-aloud.service')
                self.verify_reader()
            except (ValueError, subprocess.SubprocessError):
                print('  Reader check failed. Restoring the installation.')
            else:
                print('  Reader responding. Press Ctrl+Esc to read and Ctrl to stop.')
                return
        if self.manager == 'dnf':
            print('  Preparing Fedora speech, audio and accessibility packages…', flush=True)
            self.packages('python3-gobject', 'at-spi2-core', 'pulseaudio-utils', 'espeak-ng',
                          'glib2', 'gdk-pixbuf2', 'python3-cairo', 'gtk4', 'gtk4-layer-shell',
                          'kf6-kpackage')
            if not shutil.which('python3.14'):
                self.step('Python 3.14 for Alba', lambda: self.packages('python3.14'))
        self.ui.message('Download Plasma Read Aloud')
        with tempfile.TemporaryDirectory() as tmp:
            checkout = Path(tmp) / 'read-aloud'
            checkout.mkdir()
            archive = Path(tmp) / 'read-aloud.tar.gz'
            self.download('https://github.com/falcon-Z/plasma-read-aloud/archive/refs/heads/main.tar.gz', archive)
            self.run('tar', '-xzf', archive, '--strip-components=1', '-C', checkout)
            piper = self.args.dry_run or shutil.which('python3.14')
            print('  Installing reader and Alba voice…' if piper else '  Installing basic reader…', flush=True)
            options = ['--with-piper', 'python3.14'] if piper else []
            result = self.run('bash', checkout / 'install', *options, check=False)
            if result and result.returncode:
                if not piper:
                    raise ValueError('Reader installation failed. Check the installer output above.')
                print('  Voice installation failed. Retrying with basic speech.')
                piper = False
                self.run('bash', checkout / 'install')
            self.verify_reader()
            print('  Point at text and press Ctrl+Esc to read. Tap Ctrl to stop.')
            if not piper:
                raise ValueError('Reader started without verified Alba speech. Check Python 3.14 and retry --only accessibility.')

    def fonts(self):
        if self.fonts_ready:
            return
        for source, name in ((KDE / 'data/fonts/z0-inter', 'z0-inter'), (GNOME / 'fira-code', 'fira-code')):
            for entry in source.iterdir():
                self.copy(entry, DATA / 'fonts' / name / entry.name)
        self.run('fc-cache', '-f', DATA / 'fonts', check=False)
        self.fonts_ready = True

    def appearance(self):
        self.fonts()
        wallpaper = DATA / 'wallpapers/z0-os/moon.png'
        self.copy(KDE / 'data/wallpapers/z0-os/moon.png', wallpaper)
        if self.desktop == 'gnome':
            for key in ('font-name', 'document-font-name'):
                self.gset('org.gnome.desktop.interface', key, "'Inter 14'")
            for key in ('picture-uri', 'picture-uri-dark'):
                self.gset('org.gnome.desktop.background', key, repr(wallpaper.as_uri()))
            self.gset('org.gnome.mutter', 'dynamic-workspaces', 'true')
            self.gset('org.gnome.shell', 'favorite-apps', repr(['google-chrome.desktop', 'chatgpt.desktop', 'org.gnome.Nautilus.desktop', 'org.gnome.Ptyxis.desktop']))
        elif self.desktop == 'kde':
            self.step('Theme, icons and panel layout', self.kde_appearance)
            self.step('Center KRunner', self.center_krunner)
            self.step('Moon wallpaper', lambda: self.kde_wallpaper(wallpaper))
            self.step('Dynamic workspaces', self.kde_workspace)

    def kde_wallpaper(self, wallpaper):
        def matches():
            config = CONFIG / 'plasma-org.kde.plasma.desktop-appletsrc'
            if not config.is_file():
                return False
            installer = runpy.run_path(str(ROOT / 'kde/tools/install.py'))
            groups = installer['sections'](config.read_text())
            entries = installer['entries']
            desktops = [name for name, body in groups.items()
                        if installer['CONTAINMENT'].fullmatch(name) and
                        entries(body).get('plugin') in ('org.kde.desktopcontainment', 'org.kde.plasma.folder')]
            return bool(desktops) and all(
                entries(groups[name]).get('wallpaperplugin', 'org.kde.image') == 'org.kde.image' and
                entries(groups.get(name + '[Wallpaper][org.kde.image][General]', '')).get('Image')
                in (wallpaper.as_uri(), str(wallpaper)) for name in desktops)
        if self.args.dry_run or not matches():
            self.run('plasma-apply-wallpaperimage', wallpaper)
            if not self.args.dry_run and not matches():
                raise ValueError('Plasma has not confirmed the moon wallpaper on all desktops.')

    def center_krunner(self):
        self.kwrite('krunnerrc', 'General', 'FreeFloating', 'true', notify=True)

    def kde_workspace(self):
        self.install_tree(KDE / 'data/kwin/scripts/dynamic_workspaces', DATA / 'kwin/scripts/dynamic_workspaces')
        self.kwrite('kwinrc', 'Plugins', 'dynamic_workspacesEnabled', 'true')
        self.kde_reload(check=True)

    def hot_corners(self):
        if self.desktop == 'gnome':
            self.gset('org.gnome.desktop.interface', 'enable-hot-corners', 'false')
            return
        if self.desktop != 'kde':
            return
        for corner in ('TopLeft', 'TopRight', 'BottomLeft', 'BottomRight'):
            self.kwrite('kwinrc', 'ElectricBorders', corner, 'None', notify=True)
        # Effect shortcuts are separate from the general screen-edge actions.
        # Keep straight edges (0, 2, 4, 6), excluding only pointer corners.
        effects = {
            'overview': ('BorderActivate', 'GridBorderActivate'),
            'windowview': ('BorderActivate', 'BorderActivateAll', 'BorderActivateClass',
                           'BorderActivateClassCurrentDesktop'),
        }
        for effect, keys in effects.items():
            group = 'Effect-' + effect
            for key in keys:
                args = self.kde_key('kwinrc', group, key)
                current = '' if self.args.dry_run else self.capture('kreadconfig6', *args)
                if not current and (effect, key) != ('overview', 'BorderActivate'):
                    continue
                edges = [n.strip() for n in current.split(',') if n.strip() in ('0', '2', '4', '6')]
                # An absent Overview key restores KWin's top-left default.
                self.kwrite('kwinrc', group, key, ','.join(edges), notify=True)
        self.kde_reload(check=True)
        for effect in effects:
            self.kde_session_call('org.kde.KWin', '/Effects',
                                  'org.kde.kwin.Effects.reconfigureEffect', effect)

    def install_tree(self, source, destination):
        for item in source.rglob('*'):
            if item.is_file():
                self.copy(item, destination / item.relative_to(source))

    def kde_appearance(self):
        installer = runpy.run_path(str(ROOT / 'kde/tools/install.py'))
        # Only use the existing panel/theme plan, excluding kwinrc and the captured shortcuts.
        from types import SimpleNamespace
        plan = installer['install_plan'](SimpleNamespace(
            read_aloud=(DATA / 'plasma/plasmoids/org.kde.plasma.readaloud').is_dir(),
            phone_widget=False, phone_serial=None, dell_monitor_serial=None),
            preserve_phone=True)
        config_names = {'kdeglobals', 'breezerc', 'plasmarc', 'ksplashrc', 'kscreenlockerrc', 'plasma-org.kde.plasma.desktop-appletsrc', 'plasmashellrc'}
        data_prefixes = ('color-schemes/', 'plasma/desktoptheme/', 'plasma/look-and-feel/', 'wallpapers/', 'z0-os/login-wallpaper.py')
        plan = {key: value for key, value in plan.items() if (key[0] == 'config' and key[1] in config_names) or (key[0] == 'data' and key[1].startswith(data_prefixes))}
        import hashlib
        icon_hash = hashlib.sha256(installer['ICON_ARCHIVE'].read_bytes()).hexdigest()
        changes = installer['changes_for'](plan, icon_hash)
        if self.args.dry_run:
            print(f'    Theme and panel files to update · {len(changes)}')
            return
        if not changes:
            print('  Theme and panels already match.')
            return
        panel_service = self.run('systemctl', '--user', 'stop', 'plasma-plasmashell.service', check=False)
        if panel_service.returncode:
            raise ValueError('Plasma shell could not be stopped safely; rerun after sign-out.')
        try:
            backup = installer['apply'](changes, installer['ICON_ARCHIVE'])
            print(f'  KDE rollback backup: {backup}')
            if installer['changes_for'](plan, icon_hash):
                raise ValueError('Some Plasma files did not match after installation.')
        finally:
            self.run('systemctl', '--user', 'start', 'plasma-plasmashell.service')
        self.color_scheme('Z0Monochrome', force=True)

    def shortcuts(self):
        if self.desktop != 'kde':
            return
        # Release competing bindings before assigning Meta and the function keys.
        meta, alt, shift = 0x10000000, 0x08000000, 0x02000000
        bindings = [
            ('plasmashell', 'activate application launcher', 'Application launcher', ()),
            ('kwin', 'Window Operations Menu', 'Window menu', ()),
            ('org.kde.krunner.desktop', '_launch', 'KRunner (Super)', (0x01000022, 0x01000092, alt | 32)),
            ('plasmashell', 'next activity', 'Next activity', (meta | ord('A'),)),
            ('plasmashell', 'previous activity', 'Previous activity', (meta | shift | ord('A'),)),
            ('org_kde_powerdevil', 'Decrease Screen Brightness', 'Brightness down', (0x010000b3, alt | 0x01000031)),
            ('org_kde_powerdevil', 'Increase Screen Brightness', 'Brightness up', (0x010000b2, alt | 0x01000032)),
        ]
        for binding in bindings:
            self.step(binding[2], lambda binding=binding: self.kde_shortcut(*binding), heading=not self.args.verbose)

    def terminal(self):
        if not shutil.which('fish'):
            if self.live:
                print('  Fish is unavailable in this live image; keeping the terminal startup shell.')
            else:
                self.step('Fish', lambda: self.packages('fish'))
        fish = shutil.which('fish')
        self.fonts()
        self.copy(KDE / 'config/fish/functions/fish_prompt.fish', CONFIG / 'fish/functions/fish_prompt.fish')
        self.fish_path()
        if self.desktop == 'gnome':
            self.gset('org.gnome.Ptyxis', 'font-name', "'Fira Code 22'")
            self.gset('org.gnome.Ptyxis', 'use-system-font', 'false')
            self.gset('org.gnome.Ptyxis', 'cursor-shape', "'ibeam'")
            snapshot = json.loads((GNOME / 'settings.json').read_text())
            for key in ('copy-clipboard', 'paste-clipboard', 'new-tab', 'new-window', 'close-tab', 'search'):
                self.gset('org.gnome.Ptyxis.Shortcuts', key, snapshot['org/gnome/Ptyxis/Shortcuts'][key])
            import uuid
            profile = uuid.uuid4().hex if self.args.dry_run else self.capture('gsettings', 'get', 'org.gnome.Ptyxis', 'default-profile-uuid').strip("'")
            if not profile:
                profile = uuid.uuid4().hex
                self.gset('org.gnome.Ptyxis', 'profile-uuids', repr([profile]))
                self.gset('org.gnome.Ptyxis', 'default-profile-uuid', repr(profile))
            schema = f'org.gnome.Ptyxis.Profile:/org/gnome/Ptyxis/Profiles/{profile}/'
            if fish:
                self.gset(schema, 'custom-command', repr(fish))
                self.gset(schema, 'use-custom-command', 'true')
            self.gset(schema, 'palette', "'xterm'")
            self.gset(schema, 'opacity', '1.0')
        elif self.desktop == 'kde':
            profile = (KDE / 'data/konsole/Default.profile').read_text().replace('Noto Sans Mono,22', 'Fira Code,22')
            if not fish:
                profile = re.sub(r'^Command=.*\n', '', profile, flags=re.MULTILINE)
            self.write(DATA / 'konsole/Z0.profile', profile.replace('Name=Default', 'Name=Z0'))
            self.copy(KDE / 'data/konsole/WhiteOnBlack.colorscheme', DATA / 'konsole/WhiteOnBlack.colorscheme')
            self.kwrite('konsolerc', 'Desktop Entry', 'DefaultProfile', 'Z0.profile')
            self.kwrite('kdeglobals', 'General', 'TerminalApplication', 'konsole')
            # Merge only approved actions into the existing XML, preserving split bindings.
            import xml.etree.ElementTree as ET
            for name in ('sessionui.rc', 'konsoleui.rc'):
                source = KDE / 'data/kxmlgui5/konsole' / name
                target = DATA / 'kxmlgui5/konsole' / name
                if target.is_file():
                    root = ET.parse(target).getroot()
                else:
                    root = ET.parse(source).getroot()
                props = root.find('ActionProperties')
                if props is None:
                    props = ET.SubElement(root, 'ActionProperties')
                allowed = {'edit_copy', 'edit_paste', 'new-tab', 'new-window', 'close-session', 'edit_find', 'close-tab', 'new-view'}
                for action in ET.parse(source).getroot().findall('./ActionProperties/Action'):
                    if action.attrib.get('name') in allowed:
                        existing = next((item for item in props if item.attrib.get('name') == action.attrib['name']), None)
                        if existing is not None:
                            props.remove(existing)
                        props.append(action)
                self.write(target, ET.tostring(root, encoding='unicode'))

    def flathub(self):
        if self.flathub_ready:
            return
        if not self.args.dry_run and not shutil.which('flatpak'):
            self.packages('flatpak')
        self.run('flatpak', 'remote-add', '--user', '--if-not-exists', 'flathub',
                 'https://flathub.org/repo/flathub.flatpakrepo')
        self.run('flatpak', 'remote-modify', '--user', '--enable', 'flathub')
        if not self.args.dry_run:
            remotes = self.capture('flatpak', 'remotes', '--user', '--columns=name').splitlines()
            if 'flathub' not in remotes:
                raise ValueError('Flathub was not enabled for this account.')
        self.flathub_ready = True

    def rpm_installed(self, package):
        if self.args.dry_run:
            return False
        return self.run('rpm', '-q', '--quiet', package, check=False).returncode == 0

    def rpm_fusion(self, channel):
        repo = f'rpmfusion-{channel}'
        package = f'{repo}-release'
        version = platform.freedesktop_os_release()['VERSION_ID']
        if not version.isdecimal():
            raise ValueError('RPM Fusion setup requires a numbered Fedora release.')
        if not self.rpm_installed(package):
            self.packages(f'https://mirrors.rpmfusion.org/{channel}/fedora/{package}-{version}.noarch.rpm')
        if self.args.dry_run:
            return

        def enabled():
            return {line.split()[0] for line in self.capture('dnf', 'repo', 'list', '--enabled').splitlines()
                    if line.strip()}

        required = {repo, f'{repo}-updates'}
        missing = required - enabled()
        if missing:
            self.run('sudo', 'dnf', 'config-manager', 'setopt', *(f'{item}.enabled=1' for item in sorted(missing)))
            if not required <= enabled():
                raise ValueError(f'Could not enable {repo} and updates.')

    def codecs(self):
        # Extend Fedora's existing multimedia stack without erasing desktop packages.
        packages = ['gstreamer1-plugin-libav', 'gstreamer1-plugins-good',
                    'gstreamer1-plugins-bad-freeworld', 'gstreamer1-plugins-ugly']
        if not self.rpm_installed('ffmpeg-libs'):
            packages.append('libavcodec-freeworld')
        self.packages(*(package for package in packages if not self.rpm_installed(package)))
        if not self.args.dry_run:
            self.run('rpm', '-q', '--quiet', *packages)

    def flatpak(self, app, remote='flathub'):
        self.flathub()
        if app.startswith('https://'):
            self.run('flatpak', 'install', '--user', '-y', '--from', app)
        else:
            self.run('flatpak', 'install', '--user', '-y', remote, app)

    def download(self, url, destination):
        self.run('curl', '-fL', '--retry', '2', '-o', destination, url)

    def vendor_package(self, url):
        filename = url.split('?')[0].rsplit('/', 1)[-1]
        if self.live:
            raise ValueError('Vendor package requires system installation')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / filename
            self.download(url, path)
            self.packages(str(path))

    def vendor_script(self, url, *arguments):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'install.sh'
            self.download(url, path)
            self.run('bash', path, *arguments)

    def vendor_manual(self, name, url, command=None):
        if command and shutil.which(command):
            print(f'  {name} is already installed.')
            return
        if self.args.dry_run:
            print(f'  {name}: install official download from {url}')
            return
        if self.args.yes or self.live:
            raise ValueError(f'Download the official Linux package at {url} and rerun.')
        print(f'  Download {name} from {url}.')
        if shutil.which('xdg-open'):
            self.run('xdg-open', url, check=False)
        package = self.required('Path to the downloaded .rpm or .deb')
        if not package:
            raise ValueError(f'{name} deferred')
        path = Path(package).expanduser().resolve()
        if not path.is_file() or path.suffix not in ('.rpm', '.deb'):
            raise ValueError('A downloaded RPM or DEB package is required')
        self.packages(str(path))

    def chatgpt(self):
        if shutil.which('chatgpt') and not self.args.dry_run:
            return
        arch = os.uname().machine
        base = 'https://persistent.oaistatic.com/codex-app-prod/linux'
        if self.manager == 'dnf' and arch in ('x86_64', 'aarch64'):
            self.vendor_package(f'{base}/rpm/latest/chatgpt.{arch}.rpm')
        elif self.manager == 'apt-get' and arch in ('x86_64', 'aarch64'):
            deb_arch = 'amd64' if arch == 'x86_64' else 'arm64'
            self.vendor_package(f'{base}/deb/latest/chatgpt_{deb_arch}.deb')
        else:
            self.vendor_manual('ChatGPT Desktop', 'https://learn.chatgpt.com/docs/linux/linux-app', 'chatgpt')

    def antigravity(self):
        if (HOME / '.local/opt/antigravity/antigravity').is_file() and not self.args.dry_run:
            return
        import urllib.request
        arch = {'x86_64': 'x64', 'aarch64': 'arm'}.get(os.uname().machine)
        if not arch:
            raise ValueError('Antigravity is unavailable for this architecture')
        if self.args.dry_run:
            print('  Download the current Linux tarball from https://antigravity.google/download/')
            print('  Install Antigravity under ~/.local/opt and register its desktop launcher.')
            return
        with urllib.request.urlopen('https://antigravity.google/download/', timeout=30) as response:
            page = response.read().decode()
        match = re.search(r'https://storage\.googleapis\.com/antigravity-public/antigravity-hub/[^/"<>\s]+/linux-' + arch + r'/Antigravity\.tar\.gz', page)
        if not match or not hasattr(tarfile, 'data_filter'):
            raise ValueError('Could not discover a safely extractable official Antigravity tarball')
        destination = HOME / '.local/opt/antigravity'
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            raise ValueError(f'Existing Antigravity directory needs review: {destination}')
        with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
            archive = Path(tmp) / 'antigravity.tar.gz'
            self.download(match.group(), archive)
            extract = Path(tmp) / 'extract'
            extract.mkdir()
            with tarfile.open(archive) as bundle:
                bundle.extractall(extract, filter='data')
            binary = next((item for item in extract.rglob('antigravity') if item.is_file() and os.access(item, os.X_OK)), None)
            if binary is None:
                raise ValueError('Antigravity executable missing from archive')
            binary.parent.rename(destination)
        launcher = '[Desktop Entry]\nName=Google Antigravity\nType=Application\nCategories=Development;\nExec=' + shlex.quote(str(destination / 'antigravity')) + ' %U\nTerminal=false\n'
        self.write(DATA / 'applications/antigravity.desktop', launcher)

    def warp(self):
        if shutil.which('warp-cli') and not self.args.dry_run:
            return
        if self.live:
            raise ValueError('WARP requires an installed system')
        if self.manager == 'dnf':
            with tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp) / 'warp.repo'
                self.download('https://pkg.cloudflareclient.com/cloudflare-warp-ascii.repo', repo)
                self.run('sudo', 'install', '-m', '0644', repo, '/etc/yum.repos.d/cloudflare-warp.repo')
            self.packages('cloudflare-warp')
        else:
            self.vendor_manual('Cloudflare WARP', 'https://pkg.cloudflareclient.com/', 'warp-cli')

    def vscode(self):
        if shutil.which('code') and not self.args.dry_run:
            return
        if self.manager in ('dnf', 'zypper', 'apt-get'):
            kind = 'rpm' if self.manager in ('dnf', 'zypper') else 'deb'
            if self.live:
                raise ValueError('VS Code native package requires an installed system')
            with tempfile.TemporaryDirectory() as tmp:
                package = Path(tmp) / f'code.{kind}'
                self.download(f'https://update.code.visualstudio.com/latest/linux-{kind}-x64/stable', package)
                self.packages(str(package))
        else:
            self.vendor_manual('Visual Studio Code', 'https://code.visualstudio.com/download', 'code')

    def docker_desktop(self):
        if Path('/opt/docker-desktop').exists() and not self.args.dry_run:
            print('  Docker Desktop is installed. Checking Compose and Buildx.')
            self.docker_plugins()
            return
        if self.live:
            raise ValueError('Docker Desktop requires an installed system')
        if self.manager == 'dnf':
            self.run('sudo', 'dnf', 'config-manager', 'addrepo', '--from-repofile=https://download.docker.com/linux/fedora/docker-ce.repo', '--overwrite')
            self.vendor_package('https://desktop.docker.com/linux/main/amd64/docker-desktop-x86_64.rpm')
        else:
            self.vendor_manual('Docker Desktop', 'https://docs.docker.com/desktop/setup/install/linux/')

        self.docker_plugins()

    def docker_plugins(self):
        for plugin in ('compose', 'buildx'):
            result = self.run('docker', plugin, 'version', check=False)
            if result and result.returncode:
                if self.manager == 'dnf':
                    self.packages(f'docker-{plugin}-plugin')
                self.run('docker', plugin, 'version')

    def desktop_apps(self):
        choices = []

        def choice(name, action):
            choices.append((name, action))

        if self.manager in ('dnf', 'zypper'):
            chrome = 'https://dl.google.com/linux/direct/google-chrome-stable_current_x86_64.rpm'
        else:
            chrome = 'https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb'
        if not self.live:
            choice('Google Chrome', lambda: self.vendor_package(chrome) if not shutil.which('google-chrome') else None)
            choice('ChatGPT Desktop', self.chatgpt)
            choice('Docker Desktop', self.docker_desktop)
            choice('Cloudflare WARP', self.warp)
        else:
            print('  Native application packages are deferred until the system is installed.')
        choice('Antigravity', self.antigravity)
        for name, app in [('Postman', 'com.getpostman.Postman'), ('Bitwarden', 'com.bitwarden.desktop'), ('Todoist', 'com.todoist.Todoist'), ('Kooha', 'io.github.seadve.Kooha'), ('Notion', 'https://app.linux-packages.notion.com/notion.flatpakref')]:
            choice(name, lambda app=app: self.flatpak(app))
        if not self.live:
            choice('Visual Studio Code', self.vscode)
        if self.desktop == 'gnome':
            choice('Extension Manager', lambda: self.flatpak('com.mattjakeman.ExtensionManager'))
            if not self.live:
                choice('GNOME Tweaks', lambda: self.packages('gnome-tweaks'))

        return choices

    def applications(self):
        only = self.args.only
        choices = []
        headings = {}

        def group(title, items):
            headings[len(choices) + 1] = title
            choices.extend(items)

        if not only or 'applications' in only:
            if self.fedora:
                group('Fedora repositories and media', [
                    ('Flathub for this account', self.flathub),
                    ('RPM Fusion Free', lambda: self.rpm_fusion('free')),
                    ('RPM Fusion Nonfree', lambda: self.rpm_fusion('nonfree')),
                    ('Multimedia codecs · GStreamer and FFmpeg', self.codecs),
                ])
            group('Desktop apps', self.desktop_apps())
        runtime = None
        commands = []
        if not only or 'development' in only:
            runtime, commands, standalone = self.development()
            group('Developer tools', [('Git and terminal utilities', self.terminal_tools), runtime])
            group('Command-line apps · requires Volta', commands)
            group('Standalone tools', standalone)
        selected = self.select_apps(choices, unchecked=('Claude Code',), headings=headings)
        if self.fedora and (not only or 'applications' in only):
            free, nonfree, media = choices[1:4]
            if (nonfree in selected or media in selected) and free not in selected:
                print('  Including RPM Fusion Free for the selected repositories or codecs.')
                selected.insert(0, free)
        first_cli = next((i for i, item in enumerate(selected) if item in commands), None)
        if first_cli is not None and runtime not in selected:
            print('  Including Volta because a selected command-line app needs Node.js.')
            selected.insert(first_cli, runtime)
        if not selected:
            self.stage_skipped = True
            print('  No applications selected.')
            return
        self.run_queue(selected)

    def select_apps(self, choices, unchecked=(), headings=None):
        if self.args.yes or self.args.dry_run:
            return [item for item in choices if item[0] not in unchecked]
        numbers = set(range(1, len(choices) + 1))
        selected = {i for i, (name, _) in enumerate(choices, 1) if name not in unchecked}
        confirmed, selected = self.ui.checklist(choices, selected, headings or {})
        if confirmed:
            return [item for i, item in enumerate(choices, 1) if i in selected]
        print('  Type numbers like 1,3 to change the checked items. Type none to clear the list.')
        while True:
            for i, (name, _) in enumerate(choices, 1):
                if headings and i in headings:
                    print(f'\n  {headings[i]}')
                print(f'  [{"x" if i in selected else " "}] {i:2}  {name}')
            answer = input(f'{len(selected)} selected [Enter = accept / numbers = toggle / all / none] ').strip().lower()
            if not answer:
                return [item for i, item in enumerate(choices, 1) if i in selected]
            if answer in ('all', 'none'):
                selected = numbers.copy() if answer == 'all' else set()
                continue
            try:
                toggle = {int(n) for n in answer.replace(',', ' ').split()}
            except ValueError:
                toggle = set()
            if toggle and toggle <= numbers:
                selected ^= toggle
            else:
                print('  Choose listed numbers, for example 2, 4, 5.')

    def run_queue(self, selected):
        before = len(self.failed)
        if not self.args.dry_run:
            self.ui.message('Installing here. You can minimize this terminal and leave it open.')
        for i, (name, action) in enumerate(selected, 1):
            self.ui.queue_item(i, len(selected), name)
            started = time.monotonic()
            if self.step(name, action, heading=True) and not self.args.dry_run:
                self.ui.message(f'{name} complete · {time.monotonic() - started:.1f}s', 'ok')
        pending = len(self.failed) - before
        if self.args.dry_run:
            print(f'  Previewed {len(selected)} applications.')
        else:
            self.ui.message(f'Queue finished · {len(selected) - pending} completed · {pending} pending',
                            'warn' if pending else 'ok')
            if pending:
                print('  Retry pending items with --only applications --only development.')
        return bool(pending)

    def volta_runtime(self):
        home = HOME / '.volta'
        os.environ['VOLTA_HOME'] = str(home)
        volta = home / 'bin/volta'
        if self.args.dry_run or not volta.is_file():
            print('  Installing Volta in your home directory…', flush=True)
            self.vendor_script('https://get.volta.sh', '--skip-setup')
        # Work outside any project that pins a different Node version.
        for tool in ('node', 'npm', 'pnpm'):
            if self.args.dry_run or self.run(volta, 'which', tool, cwd=HOME, check=False,
                                            capture_output=True).returncode:
                print(f'  Installing {tool} through Volta…', flush=True)
                self.run(volta, 'install', tool, cwd=HOME)
            if not self.args.dry_run:
                path = Path(self.capture(volta, 'which', tool, cwd=HOME))
                if not path.is_relative_to(home / 'tools/image') or not path.is_file():
                    raise ValueError(f'Volta could not verify {tool} in its tool directory.')
                print(f'  {tool} · {self.capture(home / "bin" / tool, "--version", cwd=HOME)} via Volta')
        bashrc = HOME / '.bashrc'
        if bashrc.is_file() and '.bashrc.d/' in bashrc.read_text():
            self.write(HOME / '.bashrc.d/z0-volta.sh',
                       'export VOLTA_HOME="$HOME/.volta"\n'
                       'if [ "${PATH%%:*}" != "$VOLTA_HOME/bin" ]; then\n'
                       '    export PATH="$VOLTA_HOME/bin:$PATH"\nfi\n')
        else:
            self.run(volta, 'setup')
        self.fish_path()

    def fish_path(self):
        self.write(CONFIG / 'fish/conf.d/z0-os.fish',
                   'set -gx VOLTA_HOME "$HOME/.volta"\n'
                   'fish_add_path --move "$VOLTA_HOME/bin" "$HOME/.local/bin" "$HOME/Android/Sdk/platform-tools"\n')

    def terminal_tools(self):
        tools = ('git', 'gh', 'curl', 'wget', 'jq', 'rg', 'bat', 'tmux')
        missing = ['ripgrep' if name == 'rg' else name for name in tools
                   if self.args.dry_run or not shutil.which(name)]
        if missing:
            self.packages(*missing)
        else:
            print('  Git and terminal utilities already installed.')

    def development(self):
        ready = False

        def runtime():
            nonlocal ready
            self.volta_runtime()
            ready = True

        def install_cli(package):
            if not ready:
                raise ValueError('Requires a working Volta installation.')
            self.run(HOME / '.volta/bin/volta', 'install', package, cwd=HOME)

        commands = []
        standalone = []
        for name, package in [('Codex CLI', '@openai/codex'), ('Wrangler', 'wrangler'),
                              ('Cloudflare CLI', 'cf'), ('Neon CLI', 'neon'), ('WorkOS CLI', 'workos')]:
            commands.append((name, lambda package=package: install_cli(package)))
        for name, url in [('Antigravity CLI', 'https://antigravity.google/cli/install.sh'),
                          ('Claude Code', 'https://claude.ai/install.sh')]:
            standalone.append((name, lambda url=url: self.vendor_script(url)))
        return ('Volta with Node.js, npm and pnpm', runtime), commands, standalone

    def extension(self, uuid):
        import urllib.parse
        import urllib.request
        import zipfile
        dest = DATA / 'gnome-shell/extensions' / uuid
        installed = dest.is_dir() or (Path('/usr/share/gnome-shell/extensions') / uuid).is_dir()
        if not installed or self.args.dry_run:
            if self.args.dry_run:
                print(f'  Download compatible GNOME extension {uuid}')
            else:
                version = self.capture('gnome-shell', '--version').split()[-1].split('.')[0]
                query = urllib.parse.urlencode({'uuid': uuid, 'shell_version': version})
                with urllib.request.urlopen('https://extensions.gnome.org/extension-info/?' + query, timeout=30) as response:
                    info = json.load(response)
                url = info.get('download_url')
                if not url or not url.startswith('/'):
                    raise ValueError(f'No compatible extension release for GNOME {version}')
                with tempfile.TemporaryDirectory() as tmp:
                    archive = Path(tmp) / 'extension.zip'
                    self.download('https://extensions.gnome.org' + url, archive)
                    with zipfile.ZipFile(archive) as bundle:
                        for item in bundle.infolist():
                            path = Path(item.filename)
                            if path.is_absolute() or '..' in path.parts:
                                raise ValueError('Unsafe extension archive')
                            if not item.is_dir():
                                self.write(dest / path, bundle.read(item))
        self.run('gnome-extensions', 'enable', uuid, check=False)
        if not self.args.dry_run:
            import ast
            current = self.capture('gsettings', 'get', 'org.gnome.shell', 'enabled-extensions')
            enabled = ast.literal_eval(current.removeprefix('@as '))
            if uuid not in enabled:
                self.gset('org.gnome.shell', 'enabled-extensions', repr([*enabled, uuid]))
        if uuid == 'blur-my-shell@aunetx':
            self.configure_gnome_blur()

    def configure_gnome_blur(self):
        import ast
        snapshot = json.loads((GNOME / 'settings.json').read_text())
        section = 'org/gnome/shell/extensions/blur-my-shell/applications'
        for key, value in snapshot[section].items():
            self.run('dconf', 'write', f'/{section}/{key}', value)
        if self.args.dry_run:
            print('  Include Ptyxis in the Blur My Shell application list.')
            return
        whitelist = f'/{section}/whitelist'
        current = self.capture('dconf', 'read', whitelist)
        apps = ast.literal_eval(current.removeprefix('@as ')) if current else []
        if 'org.gnome.Ptyxis' not in apps:
            self.run('dconf', 'write', whitelist, repr([*apps, 'org.gnome.Ptyxis']))

    def integrations(self):
        if self.desktop == 'gnome':
            for uuid in ('blur-my-shell@aunetx', 'ClipboardManger@hossamasr.com', 'appindicatorsupport@rgcjonas.gmail.com', 'launch-new-instance@gnome-shell-extensions.gcampax.github.com', 'gsconnect@andyholmes.github.io'):
                self.step(uuid, lambda uuid=uuid: self.extension(uuid))
        elif self.desktop == 'kde':
            if not shutil.which('kdeconnect-cli'):
                self.step('KDE Connect', lambda: self.packages('kdeconnect'))

    @staticmethod
    def ddc(*args):
        result = subprocess.run(['ddcutil', *args], capture_output=True, text=True,
                                env={**os.environ, 'LC_ALL': 'C'}, timeout=30, errors='replace')
        if result.returncode:
            if args == ('detect',) and 'No displays found' in result.stdout:
                return ''
            raise ValueError('Cannot read monitor controls. Check DDC/CI in the monitor menu and I²C access.')
        return result.stdout

    def dell_monitors(self):
        detected = self.ddc('detect')
        displays = []
        for block in re.split(r'(?m)(?=^(?:Display \d+|Invalid display)\s*$)', detected):
            if not re.match(r'^Display \d+\s*$', block, re.M):
                continue
            fields = {key.strip(): value.strip() for line in block.splitlines()
                      for key, sep, value in [line.partition(':')] if sep}
            displays.append(fields)
        monitors = []
        for fields in displays:
            if fields.get('Mfg id', '').split(' ', 1)[0] != 'DEL':
                continue
            serial = fields.get('Serial number', '')
            if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', serial)
                    or sum(d.get('Serial number') == serial for d in displays) != 1):
                continue
            # Probe the same stable identifier the installed shortcut will use.
            try:
                capabilities = self.ddc('--sn', serial, 'capabilities')
                source = re.search(r'(?ims)^\s*Feature:\s*60\b(.*?)(?=^\s*Feature:|\Z)', capabilities)
                if not source or not {'0f', '11'} <= set(re.findall(r'(?m)^\s*([\da-f]{2}):', source[1].lower())):
                    continue
                current = self.ddc('--sn', serial, '--terse', 'getvcp', '60').strip()
            except (ValueError, subprocess.TimeoutExpired):
                continue
            inputs = {'VCP 60 SNC x0f': 'DisplayPort', 'VCP 60 SNC x11': 'HDMI'}
            if current not in inputs:
                continue
            model = fields.get('Model') or 'Dell'
            connector = re.sub(r'^card\d+-', '', fields.get('DRM_connector', ''))
            connector = connector or fields.get('I2C bus', '').replace('/dev/i2c-', 'Bus ')
            label = ' · '.join(filter(None, (model, connector, inputs[current])))
            monitors.append((serial, ''.join(c for c in label if c.isprintable())))
        return monitors

    def choose_monitor(self, monitors):
        if len(monitors) == 1:
            return monitors[0]
        saved = CONFIG / 'z0-os/dell-monitor-serial'
        previous = saved.read_text().strip() if saved.is_file() else None
        index = next((i for i, (serial, _) in enumerate(monitors) if serial == previous), None)
        if index is not None and not self.args.only:
            return monitors[index]
        if self.args.yes:
            if index is None:
                raise ValueError('Multiple compatible displays. Run --only monitor to choose one.')
            return monitors[index]
        index = index or 0
        if self.args.plain or not (sys.stdin.isatty() and sys.stdout.isatty()) or os.environ.get('TERM') == 'dumb':
            for i, (_, label) in enumerate(monitors, 1):
                print(f'  {i}. {label}')
            while True:
                answer = input(f'Choose a screen [Enter = {index + 1} / s = skip] ').strip().lower()
                if not answer:
                    return monitors[index]
                if answer == 's':
                    return None
                if answer.isdecimal() and len(answer) <= 6 and 1 <= int(answer) <= len(monitors):
                    return monitors[int(answer) - 1]
                print('  Choose a listed number.')

        import termios
        import tty
        print('  Choose a screen · ↑ ↓ move · Enter selects · s skips', flush=True)
        fd = sys.stdin.fileno()
        original = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            while True:
                width = max(10, shutil.get_terminal_size().columns - 6)
                for i, (_, label) in enumerate(monitors):
                    print(f'\033[2K  {">" if i == index else " "} {label[:width]}')
                sys.stdout.flush()
                key = os.read(fd, 1)
                if key in (b'\r', b'\n'):
                    return monitors[index]
                if key in (b's', b'S', b''):
                    return None
                if key == b'\x1b':
                    for _ in range(2):
                        if select.select([fd], [], [], 0.2)[0]:
                            key += os.read(fd, 1)
                if key in (b'\x1b[A', b'\x1bOA'):
                    index = (index - 1) % len(monitors)
                elif key in (b'\x1b[B', b'\x1bOB'):
                    index = (index + 1) % len(monitors)
                print(f'\033[{len(monitors)}A', end='')
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, original)

    def kde_monitor_shortcut(self):
        component = 'dell-monitor-input-toggle.desktop'
        label = 'Switch Dell Monitor Input'
        action = repr([component, '_launch', label, label])
        key = ([0x08000000 | 0x01000030, 0, 0, 0],)  # Qt Alt + F1
        destination = ('org.kde.kglobalaccel', '/kglobalaccel')

        def owners():
            result = self.kde_session_call(*destination, 'org.kde.KGlobalAccel.globalShortcutsByKey',
                                           repr(key), '(0,)')
            if result == '(@a(ssssssaiai) [],)':
                return set()
            # gdbus annotates empty arrays, e.g. a launcher with no default keys.
            try:
                entries = ast.literal_eval(result.replace('@ai []', '[]'))[0]
                return {(entry[2], entry[0]) for entry in entries}
            except (SyntaxError, ValueError, TypeError, IndexError) as error:
                raise ValueError('Could not verify the active Alt+F1 binding.') from error

        target = {(component, '_launch')}
        active = owners()
        if active == target:
            return
        if active == {('plasmashell', 'activate application launcher')}:
            self.kde_shortcut('plasmashell', 'activate application launcher', 'Application launcher', ())
        elif active:
            raise ValueError(f'Alt+F1 is already assigned to {sorted(active)[0][0]}. Check System Settings → Shortcuts.')

        # A new desktop entry must be discovered and registered before KDE can
        # activate it. Writing kglobalshortcutsrc alone only affects a future login.
        self.backup_file(CONFIG / 'kglobalshortcutsrc')
        self.run('kbuildsycoca6', '--noincremental', timeout=45)
        self.kde_session_call(*destination, 'org.kde.KGlobalAccel.doRegister', action)
        # SetPresent | NoAutoloading makes the requested key active immediately.
        self.kde_session_call(*destination, 'org.kde.KGlobalAccel.setShortcutKeys', action, repr([key]), '6')
        if owners() != target:
            raise ValueError('KDE did not activate Alt+F1 for the Dell monitor.')
        self.restored += 1

    def dell(self):
        if self.args.dry_run:
            print('  Check HDMI and DisplayPort switching. Choose a screen only if several qualify.')
            return
        if not shutil.which('ddcutil'):
            # Avoid a package installation on laptops with only a non-Dell screen.
            displays = []
            for connector in Path('/sys/class/drm').glob('card*-*/edid'):
                try:
                    header = connector.read_bytes()[:10]
                except OSError:
                    continue
                if len(header) == 10:
                    displays.append(header[8:10])
            if displays and b'\x10\xac' not in displays:
                print('  No Dell display connected.')
                self.stage_skipped = True
                return
            print('  Installing ddcutil to check monitor controls…', flush=True)
            self.packages('ddcutil')
        print('  Checking connected displays…', flush=True)
        monitors = self.dell_monitors()
        if not monitors:
            print('  No compatible Dell found. For input switching, enable DDC/CI and use HDMI or DisplayPort.')
            self.stage_skipped = True
            return
        selected = self.choose_monitor(monitors)
        if not selected:
            self.stage_skipped = True
            return
        serial, label = selected
        print(f'  Selected {label}')
        self.write(CONFIG / 'z0-os/dell-monitor-serial', serial + '\n')
        if self.desktop == 'gnome':
            if self.manager == 'dnf':
                dependencies = [package for binary, package in (('zenity', 'zenity'), ('notify-send', 'libnotify'),
                                                                ('flock', 'util-linux')) if not shutil.which(binary)]
                self.packages(*dependencies)
            self.run('bash', ROOT / 'gnome/setup.sh', '--dell-monitor')
        elif self.desktop == 'kde':
            helper = DATA / 'z0-os/dell-monitor-input-toggle'
            self.write(helper, (ROOT / 'kde/optional/dell-monitor-input-toggle').read_text().replace('@MONITOR_SERIAL@', serial))
            entry = (ROOT / 'kde/optional/dell-monitor-input-toggle.desktop').read_text().replace('"@MONITOR_HELPER@"', 'bash ' + shlex.quote(str(helper)))
            self.write(DATA / 'applications/dell-monitor-input-toggle.desktop', entry)
            self.capture('bash', helper, '--dry-run')
            self.kde_monitor_shortcut()
        print('  Alt+F1 switches between HDMI and DisplayPort.')

    def install_adb(self):
        if os.uname().machine != 'x86_64':
            self.packages('adb' if self.manager == 'apt-get' else 'android-tools')
            return
        import zipfile
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / 'platform-tools.zip'
            self.download('https://dl.google.com/android/repository/platform-tools-latest-linux.zip', archive)
            destination = HOME / 'Android/Sdk'
            with zipfile.ZipFile(archive) as bundle:
                for item in bundle.infolist():
                    path = Path(item.filename)
                    if path.is_absolute() or '..' in path.parts or path.parts[0] != 'platform-tools':
                        raise ValueError('Unexpected Android platform-tools archive member')
                    if not item.is_dir():
                        target = destination / path
                        self.write(target, bundle.read(item))
                        mode = item.external_attr >> 16
                        if mode & 0o111:
                            target.chmod(target.stat().st_mode | 0o111)
            (destination / 'platform-tools/adb').chmod(0o755)

    def install_scrcpy(self):
        if os.uname().machine != 'x86_64':
            self.packages('scrcpy')
            return
        import urllib.request
        with urllib.request.urlopen('https://api.github.com/repos/Genymobile/scrcpy/releases/latest', timeout=30) as response:
            release = json.load(response)
        url = next((asset['browser_download_url'] for asset in release['assets'] if re.fullmatch(r'scrcpy-linux-x86_64-v[0-9.]+\.tar\.gz', asset['name'])), None)
        if not url or not hasattr(tarfile, 'data_filter'):
            raise ValueError('No supported official Linux scrcpy archive')
        if not url.startswith('https://github.com/Genymobile/scrcpy/releases/download/'):
            raise ValueError('Unexpected scrcpy download origin')
        destination = HOME / '.local/opt'
        destination.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=destination) as tmp:
            archive = Path(tmp) / 'scrcpy.tar.gz'
            self.download(url, archive)
            extract = Path(tmp) / 'extract'
            extract.mkdir()
            with tarfile.open(archive) as bundle:
                bundle.extractall(extract, filter='data')
            executable = next((item for item in extract.rglob('scrcpy') if item.is_file() and os.access(item, os.X_OK)), None)
            if executable is None:
                raise ValueError('Missing scrcpy binary')
            target = destination / executable.parent.name
            if not target.exists():
                executable.parent.rename(target)
            launcher = HOME / '.local/bin/scrcpy'
            self.write(launcher, '#!/usr/bin/env bash\nexec ' + shlex.quote(str(target / 'scrcpy')) + ' "$@"\n')
            launcher.chmod(0o755)

    def adb_devices(self):
        devices = {}
        for line in self.capture('adb', 'devices').splitlines()[1:]:
            fields = line.split()
            if len(fields) >= 2 and fields[1] == 'device' and not fields[0].startswith('emulator-'):
                transport = fields[0]
                try:
                    serial = self.capture('adb', '-s', transport, 'shell', 'getprop', 'ro.serialno')
                    model = self.capture('adb', '-s', transport, 'shell', 'getprop', 'ro.product.model')
                    if re.fullmatch(r'[A-Za-z0-9_-]+', serial):
                        devices[serial] = (model, transport)
                except subprocess.SubprocessError:
                    continue
        return devices

    @staticmethod
    def adb_pair(address, secret):
        print('  Phone found. Confirming pairing…', flush=True)
        # ADB prints its own code prompt even when the QR secret is piped in.
        result = subprocess.run(['adb', 'pair', address], input=secret + '\n', text=True,
                                capture_output=True, timeout=30)
        if result.returncode or 'successfully paired' not in (result.stdout + result.stderr).lower():
            raise ValueError('Android did not confirm pairing. Reopen Wireless debugging and try again.')
        print('  Pairing confirmed.')

    def qr_pair(self):
        service = 'studio-' + secrets.token_hex(8)
        secret = secrets.token_hex(12)
        payload = f'WIFI:T:ADB;S:{service};P:{secret};;'
        print('  On your phone, tap “Pair device with QR code” and scan below. No typing needed.', flush=True)
        subprocess.run(['qrencode', '-t', 'ANSIUTF8' if self.ui.fancy else 'ASCII'], input=payload, text=True, check=True)
        print('  Type b and press Enter to go back.')
        if not self.ui.fancy:
            print('  Waiting up to 90 seconds for a Wi-Fi connection.')
        deadline = time.monotonic() + 90
        try:
            while (remaining := deadline - time.monotonic()) > 0:
                if self.ui.fancy:
                    print(f'\r  Waiting for phone on Wi-Fi · {int(remaining) + 1:2}s left    ', end='', flush=True)
                services = self.capture('adb', 'mdns', 'services')
                for line in services.splitlines():
                    fields = line.split()
                    if (len(fields) >= 3 and fields[0].rstrip('.') == service
                            and '_adb-tls-pairing._tcp' in fields[1]):
                        print()
                        self.adb_pair(fields[2], secret)
                        return True
                if select.select([sys.stdin], [], [], 1)[0]:
                    if input().strip().lower() == 'b':
                        return False
        finally:
            print()
        print('  Scan timed out. Check that both devices are on the same Wi-Fi.')
        return False

    def wireless_pair(self):
        from getpass import getpass
        print('  Android mirroring · Connect both devices to the same Wi-Fi.')
        print('  On Android, open Settings → Developer options → Wireless debugging and turn it on.')
        qr = bool(shutil.which('qrencode'))
        while True:
            options = 'Enter = scan QR code / m = six-digit code' if qr else 'Enter = six-digit code'
            method = input(f'Connect [{options} / u = check USB / s = skip] ').strip().lower()
            if method == 'u':
                return 'usb'
            if method == 's':
                return False
            try:
                if qr and method in ('', 'q'):
                    if self.qr_pair():
                        return True
                elif method in ('m', ''):
                    print('  Tap “Pair device with pairing code”. Use the address from that pop-up.')
                    address = self.required('Pairing IP:port')
                    if not address:
                        return False
                    code = getpass('  Six-digit code shown on the phone: ').strip()
                    if not re.fullmatch(r'[0-9]{6}', code):
                        print('  Expected six digits. Try again.')
                        continue
                    self.adb_pair(address, code)
                    return True
            except (OSError, subprocess.SubprocessError, ValueError) as error:
                print(f'  Pairing unsuccessful — {error}. Retry or choose another method.')

    def available_phones(self):
        available = {}
        for line in self.capture('kdeconnect-cli', '--list-available', '--id-name-only').splitlines():
            fields = line.split(maxsplit=1)
            if len(fields) == 2 and re.fullmatch(r'[A-Za-z0-9_-]+', fields[0]):
                available[fields[0]] = fields[1]
        return available

    def clipboard_pair(self, model):
        if self.desktop == 'kde':
            available = self.available_phones()
            matches = [key for key, name in available.items() if name.casefold() == model.casefold()]
            if len(matches) == 1:
                self.kdeconnect_clipboard(matches[0])
                return
            if not available:
                print(f'  Open KDE Connect on {model} and accept the pairing request on both devices.')
                subprocess.Popen(['systemsettings', 'kcm_kdeconnect'], start_new_session=True)
                input('Press Enter to check the connection. ')
                available = self.available_phones()
            if not available:
                raise ValueError('No paired phone is reachable in KDE Connect.')
            for index, name in enumerate(available.values(), 1):
                print(f'  {index}. {name}')
            answer = input(f'Which device is {model}? [Enter = 1 / s = skip] ').strip().lower()
            if answer == 's':
                return
            index = int(answer or '1') - 1
            if not 0 <= index < len(available):
                raise ValueError('Invalid KDE Connect device selection')
            self.kdeconnect_clipboard(list(available)[index])
        elif self.desktop == 'gnome':
            subprocess.Popen(['gnome-extensions', 'prefs', 'gsconnect@andyholmes.github.io'], start_new_session=True)
            input('Accept pairing in GSConnect, then press Enter to check. ')
            self.gsconnect_clipboard()
        print('  To test phone-side sharing, copy text on each device and paste on the other.')

    def kdeconnect_clipboard(self, device):
        if not re.fullmatch(r'[A-Za-z0-9_-]+', device):
            raise ValueError('Invalid KDE Connect device ID')
        endpoint = ('gdbus', 'call', '--session', '--dest', 'org.kde.kdeconnect', '--object-path', f'/modules/kdeconnect/devices/{device}', '--method')
        if 'true' not in self.capture(*endpoint, 'org.kde.kdeconnect.device.isPaired'):
            raise ValueError('KDE Connect has not confirmed pairing')
        check = (*endpoint, 'org.kde.kdeconnect.device.isPluginEnabled', 'kdeconnect_clipboard')
        if self.capture(*check) != '(true,)':
            self.run(*endpoint, 'org.kde.kdeconnect.device.setPluginEnabled', 'kdeconnect_clipboard', 'true')
        config = CONFIG / 'kdeconnect' / device / 'kdeconnect_clipboard/config'
        self.kwrite(config, 'General', 'autoShare', 'true')
        self.run('gdbus', 'emit', '--session', '--object-path', f'/kdeconnect/{device}/kdeconnect_clipboard',
                 '--signal', 'org.kde.kdeconnect.config.configChanged')
        if self.capture(*check) != '(true,)':
            raise ValueError('KDE Connect did not enable clipboard sharing.')
        print('  Verified KDE Connect pairing and desktop clipboard settings.')

    def gsconnect_clipboard(self):
        import ast
        schema_dir = DATA / 'gnome-shell/extensions/gsconnect@andyholmes.github.io/schemas'
        if not schema_dir.is_dir():
            schema_dir = Path('/usr/share/gnome-shell/extensions/gsconnect@andyholmes.github.io/schemas')
        if not schema_dir.is_dir():
            raise ValueError('GSConnect settings unavailable; open its settings and enable Clipboard')
        base = ('gsettings', '--schemadir', str(schema_dir))
        root = 'org.gnome.Shell.Extensions.GSConnect'
        devices = ast.literal_eval(self.capture(*base, 'get', root, 'devices').removeprefix('@as '))
        paired = []
        for device in devices:
            if not re.fullmatch(r'[A-Za-z0-9_-]+', device):
                continue
            path = f'/org/gnome/shell/extensions/gsconnect/device/{device}/'
            schema = f'{root}.Device:{path}'
            if self.capture(*base, 'get', schema, 'paired') == 'true':
                name = self.capture(*base, 'get', schema, 'name')
                paired.append((name, schema, path))
        if not paired:
            raise ValueError('GSConnect did not report a paired phone')
        for index, (name, _, _) in enumerate(paired, 1):
            print(f'{index}. {name}')
        idx = 0 if len(paired) == 1 else int(input('Select the paired phone to enable clipboard [1]: ') or '1') - 1
        if not 0 <= idx < len(paired):
            raise ValueError('Invalid paired device selection')
        _, schema, path = paired[idx]
        disabled = ast.literal_eval(self.capture(*base, 'get', schema, 'disabled-plugins').removeprefix('@as '))
        if 'clipboard' in disabled:
            self.run(*base, 'set', schema, 'disabled-plugins', repr([name for name in disabled if name != 'clipboard']))
        clipboard = f'{root}.Plugin.Clipboard:{path}plugin/clipboard/'
        for key in ('receive-content', 'send-content'):
            self.run(*base, 'set', clipboard, key, 'true')

    def phone_dependencies(self):
        if self.args.dry_run:
            print('  Prepare ADB, current scrcpy, QR rendering, Python D-Bus and desktop integration.')
            return
        if not shutil.which('adb'):
            print('  Installing Android platform tools…', flush=True)
            self.install_adb()

        def supports_mirroring():
            if not shutil.which('scrcpy'):
                return False
            help_text = self.capture('scrcpy', '--help')
            return all(flag in help_text for flag in ('--list-apps', '--new-display', '--keep-active'))

        if not supports_mirroring():
            print('  Installing scrcpy for mirroring and app search…', flush=True)
            self.install_scrcpy()
            if not supports_mirroring():
                raise ValueError('A current scrcpy with virtual display support is required before pairing.')
        if not shutil.which('qrencode'):
            self.step('QR code renderer', lambda: self.packages('qrencode'))
        if not shutil.which('qrencode'):
            print('  QR rendering unavailable. Manual pairing is available.')
        if self.desktop == 'gnome':
            self.step('GSConnect', lambda: self.extension('gsconnect@andyholmes.github.io'))
        elif self.desktop == 'kde' and not shutil.which('kdeconnect-cli'):
            self.step('KDE Connect', lambda: self.packages('kdeconnect'))
        probe = ('/usr/bin/python3', '-c', 'import dbus; from gi.repository import Gio, GLib')
        if self.manager == 'dnf' and self.run(*probe, check=False, stderr=subprocess.DEVNULL).returncode:
            self.packages('python3-dbus', 'python3-gobject')
        self.run(*probe)
        self.run('adb', 'start-server')

    def setup_phone(self):
        print('  Checking phone tools…', flush=True)
        self.phone_dependencies()
        self.phone()

    def phone(self):
        if self.args.dry_run:
            print('  Detect phones, choose QR or manual pairing, then verify clipboard sharing.')
            return
        devices = self.adb_devices()
        saved = CONFIG / 'phone-runner/settings.json'
        if not devices and self.desktop == 'kde' and saved.is_file():
            serial = json.loads(saved.read_text()).get('serial')
            if isinstance(serial, str) and re.fullmatch(r'[A-Za-z0-9_-]+', serial):
                self.step('Restore the saved phone widget and KRunner search', lambda: self.install_phone(serial))
                devices = self.adb_devices()
                if not devices:
                    print('  Saved phone offline. Enable Wireless debugging on the same Wi-Fi or reconnect USB.')
                    if self.args.yes or self.ask('Keep the saved phone and reconnect automatically?'):
                        return
        if not devices:
            print('  ADB found no authorized phones. Connect by USB and allow debugging, or pair over Wi-Fi.')
            if self.desktop == 'kde' and shutil.which('kdeconnect-cli'):
                try:
                    names = self.available_phones().values()
                    if names:
                        print(f'  KDE Connect sees {", ".join(names)} for clipboard sharing. Mirroring needs ADB.')
                except subprocess.SubprocessError:
                    print('  KDE Connect status unavailable.')
        while True:
            if devices:
                print('  Connected through ADB · ' + ', '.join(model for model, _ in devices.values()))
                if self.args.yes:
                    break
                answer = input('Use connected phones [Enter = continue / a = add another] ').strip().lower()
                if answer in ('', 'n', 'no'):
                    break
                if answer not in ('a', 'y', 'yes'):
                    print('  Press Enter to continue or type a to add a phone.')
                    continue
            elif self.args.yes:
                raise ValueError('No authorized phone. Rerun --only phone to pair interactively.')
            result = self.wireless_pair()
            if result == 'usb':
                connected = self.adb_devices()
                if not connected.keys() - devices.keys():
                    print('  No new phone found. Allow USB debugging on the phone and check the cable.')
                devices = connected
                continue
            if not result:
                if not devices:
                    self.stage_skipped = True
                    return
                break
            deadline = time.monotonic() + 20
            while (remaining := deadline - time.monotonic()) > 0:
                print(f'  Checking the ADB connection · {int(remaining) + 1}s left', flush=True)
                paired = self.adb_devices()
                if paired.keys() - devices.keys():
                    devices = paired
                    break
                time.sleep(2)
            else:
                print('  Open the main Wireless debugging screen, outside the pairing pop-up.')
                address = self.required('Connection IP:port')
                if address:
                    self.run('adb', 'connect', address)
                paired = self.adb_devices()
                if not paired.keys() - devices.keys():
                    raise ValueError('No new phone connected through ADB. Check Wireless debugging.')
                devices = paired
        for serial, (model, _) in devices.items():
            if self.args.yes:
                print('  Interactive clipboard pairing deferred.')
                continue
            if self.desktop == 'kde' and not shutil.which('kdeconnect-cli'):
                print('  KDE Connect is unavailable; continuing with ADB and mirroring.')
            else:
                self.step(f'{model} clipboard', lambda model=model: self.clipboard_pair(model))
        choices = list(devices)
        primary = choices[0]
        if len(choices) > 1:
            saved = CONFIG / 'z0-os/phones.json'
            preferred = json.loads(saved.read_text()).get('primary') if saved.is_file() else None
            if preferred in devices:
                primary = preferred
            elif self.args.yes:
                raise ValueError('Multiple phones connected. Rerun --only phone to choose a primary device.')
        if len(choices) > 1 and not self.args.yes:
            for index, serial in enumerate(choices, 1):
                print(f'{index}. {devices[serial][0]}')
            answer = input(f'Primary phone for the widget and search [Enter = {choices.index(primary) + 1}] ').strip()
            if answer:
                index = int(answer) - 1
                if not 0 <= index < len(choices):
                    raise ValueError('Invalid primary phone selection')
                primary = choices[index]
        self.write(CONFIG / 'z0-os/phones.json', json.dumps({'primary': primary, 'devices': {serial: model for serial, (model, _) in devices.items()}}, indent=2))
        self.install_phone(primary)
        print('  Use the Phone widget to mirror or search your connected device.')

    def install_phone(self, serial):
        if self.desktop == 'kde':
            self.run('/usr/bin/python3', ROOT / 'kde/optional/phone-widget/install.py', '--phone-serial', serial)
        elif self.desktop == 'gnome':
            installer = runpy.run_path(str(ROOT / 'kde/optional/phone-widget/install.py'))
            plan = installer['build_runner_plan'](CONFIG, DATA, serial)
            self.write(CONFIG / 'phone-runner/settings.json', plan['config', 'phone-runner/settings.json'])
            self.run('bash', ROOT / 'gnome/setup.sh', '--phone')

    def execute(self):
        self.ui.banner(self.desktop, self.live, self.args.dry_run)
        if not self.args.dry_run:
            if self.live:
                print('  Applying temporary accessibility and screen-corner settings.')
            else:
                print('  System packages may ask for your password.')
        only = set(self.args.only or ())
        stages = []

        def include(key):
            return not only or key in only

        def preferences():
            if self.live or include('accessibility'):
                self.step('Zoom, keyboard controls and dark mode', self.accessibility)
            if self.desktop in ('kde', 'gnome'):
                self.step('Disable hot corners', self.hot_corners)
            if not self.live and self.desktop == 'kde' and include('accessibility'):
                self.step('Read Aloud and Alba voice', self.read_aloud)

        def desktop():
            if include('appearance'):
                self.step('Appearance', self.appearance)
            if include('shortcuts') and self.desktop == 'kde':
                self.step('Keyboard shortcuts', self.shortcuts)
            if include('terminal'):
                self.step('Terminal and Fish', self.terminal)
            if include('integrations') and (self.desktop == 'gnome' or 'integrations' in only):
                self.step('Desktop integrations', self.integrations)

        if self.live or include('accessibility') or 'appearance' in only:
            title = 'Accessibility and screen corners' if self.live or include('accessibility') else 'Screen corners'
            stages.append((title, preferences))
        if not self.live:
            if not only or only.intersection({'appearance', 'shortcuts', 'terminal', 'integrations'}):
                stages.append(('Desktop preferences', desktop))
            if include('monitor') and self.desktop in ('gnome', 'kde'):
                stages.append(('Monitor controls', self.dell))
            if include('phone'):
                stages.append(('Android phone', self.setup_phone))
            if include('applications') or include('development'):
                stages.append(('Choose software', self.applications))

        for i, (title, action) in enumerate(stages, 1):
            phone = action == self.setup_phone
            description = 'Set up screen mirroring and clipboard sharing.' if phone else ''
            self.ui.section(title, i, len(stages))
            self.stage(title, action, description, automatic=not phone)
        status = 'Previewed' if self.args.dry_run else 'Completed'
        count = len(self.done)
        self.ui.summary(f'{status} {count} step{"s" if count != 1 else ""} · {len(self.skipped)} skipped · {len(self.failed)} pending',
                        bool(self.failed))
        for name, error in self.failed:
            print(f'  {name} — {error}')
        if self.backup:
            print(f'  Settings backup: {self.backup}')

        return 1 if self.failed else 0


def main():
    parser = argparse.ArgumentParser(
        prog='setup.sh', description='Z0 OS · Set up or restore your Linux workstation.',
        epilog='Use --dry-run for a preview. Add --verbose for individual commands and file paths.')
    parser.add_argument('--plain', action='store_true', help='use line-based selection without styling or screen redraws')
    parser.add_argument('--verbose', action='store_true', help='show commands and file writes')
    parser.add_argument('--dry-run', action='store_true', help='preview without applying changes')
    parser.add_argument('--yes', action='store_true', help='accept default selections; interactive device pairing is deferred')
    parser.add_argument('--live', action='store_true', help='apply accessibility settings only, without prompts or sudo')
    parser.add_argument('--desktop', choices=('gnome', 'kde', 'other'), help='override desktop detection')
    parser.add_argument('--only', action='append', choices=('accessibility', 'appearance', 'shortcuts', 'terminal', 'applications', 'development', 'integrations', 'monitor', 'phone'), help='run only the selected category (repeatable)')
    args = parser.parse_args()
    if os.getuid() == 0 and not args.dry_run:
        parser.error('Run setup as the desktop user, without sudo.')
    try:
        return Setup(args).execute()
    except BrokenPipeError:
        sys.stdout = open(os.devnull, 'w')
        return 1
    except (KeyboardInterrupt, EOFError):
        print('\nSetup paused. Rerun to continue.')
        return 130


if __name__ == '__main__':
    sys.exit(main())
