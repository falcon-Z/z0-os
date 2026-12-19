"""Guided personal Linux workstation setup."""
import argparse
import ast
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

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
        self.live = self.choose_live_mode()
        self.manager = next((name for name in ('dnf', 'apt-get', 'pacman', 'zypper') if shutil.which(name)), None)
        self.failed = []
        self.done = []
        self.backup = None
        os.environ['PATH'] = os.pathsep.join([str(HOME / '.local/bin'), str(HOME / '.volta/bin'), str(HOME / 'Android/Sdk/platform-tools'), os.environ.get('PATH', '')])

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

    def choose_live_mode(self):
        if self.args.live:
            return True
        detected = self.detect_live()
        if detected:
            print(f'Live environment detected ({detected}).')
            return True
        if self.args.dry_run or self.args.yes:
            print('No live-session marker detected; using installed-system defaults.')
            return False
        print('Choose the setup environment:')
        print('  1. Live Linux session — rootless, temporary setup')
        print('  2. Installed Linux system — full workstation setup')
        while True:
            answer = input('Setup mode [2]: ').strip().lower()
            if answer in ('1', 'live'):
                return True
            if answer in ('', '2', 'installed'):
                return False
            print('Enter 1 for Live or 2 for Installed.')

    @staticmethod
    def detect_desktop():
        desktop = os.environ.get('XDG_CURRENT_DESKTOP', '').upper().split(':')
        if 'GNOME' in desktop:
            return 'gnome'
        if 'KDE' in desktop:
            return 'kde'
        return 'other'

    def ask(self, text, default=True):
        if self.args.dry_run or self.args.yes:
            return default
        suffix = ' [Y/n] ' if default else ' [y/N] '
        while True:
            answer = input(text + suffix).strip().lower()
            if answer in ('', 'y', 'yes', 'n', 'no'):
                return default if not answer else answer in ('y', 'yes')

    def run(self, *command, check=True, **kwargs):
        command = [str(arg) for arg in command]
        if self.live and Path(command[0]).name == 'sudo':
            raise ValueError('Administrator commands are deferred in live-session mode')
        print('  $', shlex.join(command), flush=True)
        if self.args.dry_run:
            return None
        return subprocess.run(command, check=check, **kwargs)

    def capture(self, *command):
        return subprocess.run([str(item) for item in command], check=True, text=True, capture_output=True, timeout=15).stdout.strip()

    def stage(self, name, action, default=True, automatic=False):
        print(f'\n=== {name} ===')
        if not automatic and not self.ask('Apply this stage?', default):
            print('Skipped.')
            return
        try:
            action()
            self.done.append(name)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            self.failed.append((name, str(error)))
            print(f'Pending: {error}')

    def step(self, name, action):
        try:
            action()
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            self.failed.append((name, str(error)))
            print(f'Pending {name}: {error}')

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
        print(f'  Write {path}')
        if self.args.dry_run:
            return
        self.backup_file(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
            file.write(content.encode() if isinstance(content, str) else content)
            pending = Path(file.name)
        try:
            pending.chmod(path.stat().st_mode & 0o777 if path.is_file() else 0o644)
            pending.replace(path)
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

    def kwrite(self, filename, group, key, value):
        self.backup_file(CONFIG / filename)
        command = ['kwriteconfig6', '--file', filename]
        for component in group.split(']['):
            command.extend(['--group', component])
        self.run(*command, '--key', key, value)

    def kde_reload(self, check=False):
        if shutil.which('qdbus6') or self.args.dry_run:
            self.run('qdbus6', 'org.kde.KWin', '/KWin', 'reconfigure', check=check)
        elif shutil.which('gdbus'):
            self.run('gdbus', 'call', '--session', '--dest', 'org.kde.KWin', '--object-path', '/KWin', '--method', 'org.kde.KWin.reconfigure', check=check)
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
            self.step('Dark mode', lambda: self.run('plasma-apply-colorscheme', 'BreezeDark'))
        else:
            print('  No magnifier adapter for this desktop yet.')
        if self.desktop in ('gnome', 'kde') and not self.live:
            self.step('Read Aloud', self.read_aloud)

    def kde_magnifier(self):
        print('  Configure magnifier: Push tracking and 1.5x zoom increment.')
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
        print('  Configure magnifier keyboard shortcuts.')
        self.backup_file(CONFIG / 'kglobalshortcutsrc')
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
                      self.kde_set_magnifier_shortcut(action, label, keys))

    def kde_set_magnifier_shortcut(self, action, label, keys):
        action_id = repr(['kwin', action, 'KWin', label])
        # D-Bus marshals each Qt key sequence as a struct containing four integers.
        sequences = [([key, 0, 0, 0],) for key in keys]
        destination = ('org.kde.kglobalaccel', '/kglobalaccel')
        self.kde_session_call(*destination, 'org.kde.KGlobalAccel.setForeignShortcutKeys',
                              action_id, repr(sequences))
        active = self.kde_session_call(*destination, 'org.kde.KGlobalAccel.shortcutKeys', action_id)
        if not self.args.dry_run:
            if active == '(@a(ai) [],)':
                raise ValueError(f'{label}: no shortcut is registered in the current session.')
            registered = ast.literal_eval(active)[0]
            if {tuple(sequence[0]) for sequence in registered} != {tuple(sequence[0]) for sequence in sequences}:
                raise ValueError(f'{label}: KDE did not register the requested shortcuts (possible conflict).')
            print(f'  Verified {label} shortcuts in the running session.')

    def read_aloud(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkout = Path(tmp) / 'read-aloud'
            checkout.mkdir()
            archive = Path(tmp) / 'read-aloud.tar.gz'
            self.download('https://github.com/falcon-Z/plasma-read-aloud/archive/refs/heads/main.tar.gz', archive)
            self.run('tar', '-xzf', archive, '--strip-components=1', '-C', checkout)
            result = self.run('bash', checkout / 'install', check=False)
            if result is not None and result.returncode:
                raise ValueError('Reader dependencies or session support missing. Retry after installing them.')
            settings = CONFIG / 'plasma-read-aloud/settings.json'
            if self.args.dry_run or not settings.exists():
                self.copy(ROOT / 'kde/optional/read-aloud/settings.json', settings)
            else:
                values = json.loads(settings.read_text())
                values.update(rate=1.2, voice='en_GB-alba-medium')
                self.write(settings, json.dumps(values, indent=2) + '\n')
            if shutil.which('python3.14') or self.args.dry_run:
                self.run('bash', checkout / 'install', '--with-piper', 'python3.14')
            else:
                print('  Piper voice setup needs Python 3.14; speech fallback depends on installed runtime.')

    def fonts(self):
        for source, name in ((KDE / 'data/fonts/z0-inter', 'z0-inter'), (GNOME / 'fira-code', 'fira-code')):
            for entry in source.iterdir():
                self.copy(entry, DATA / 'fonts' / name / entry.name)
        self.run('fc-cache', '-f', DATA / 'fonts', check=False)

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
            if self.ask('Restore the preferred GNOME dock favorites?', not self.live):
                self.gset('org.gnome.shell', 'favorite-apps', repr(['google-chrome.desktop', 'chatgpt.desktop', 'org.gnome.Nautilus.desktop', 'org.gnome.Ptyxis.desktop']))
        elif self.desktop == 'kde':
            for key in ('font', 'menuFont', 'toolBarFont'):
                self.kwrite('kdeglobals', 'General', key, 'Inter,14,-1,5,50,0,0,0,0,0')
            self.run('plasma-apply-wallpaperimage', wallpaper, check=False)
            self.install_tree(KDE / 'data/kwin/scripts/dynamic_workspaces', DATA / 'kwin/scripts/dynamic_workspaces')
            self.kwrite('kwinrc', 'Plugins', 'dynamic_workspacesEnabled', 'true')
            self.kde_reload()
            if self.ask('Apply KDE custom theme and panel layout?', not self.live):
                self.kde_appearance()

    def install_tree(self, source, destination):
        for item in source.rglob('*'):
            if item.is_file():
                self.copy(item, destination / item.relative_to(source))

    def kde_appearance(self):
        installer = runpy.run_path(str(ROOT / 'kde/tools/install.py'))
        # Only use the existing panel/theme plan, excluding kwinrc and the captured shortcuts.
        from types import SimpleNamespace
        plan = installer['install_plan'](SimpleNamespace(read_aloud=False, phone_widget=False, phone_serial=None, dell_monitor_serial=None))
        config_names = {'kdeglobals', 'breezerc', 'plasmarc', 'ksplashrc', 'kscreenlockerrc', 'plasma-org.kde.plasma.desktop-appletsrc', 'plasmashellrc'}
        data_prefixes = ('color-schemes/', 'plasma/desktoptheme/', 'plasma/look-and-feel/', 'wallpapers/', 'z0-os/login-wallpaper.py')
        plan = {key: value for key, value in plan.items() if (key[0] == 'config' and key[1] in config_names) or (key[0] == 'data' and key[1].startswith(data_prefixes))}
        import hashlib
        changes = installer['changes_for'](plan, hashlib.sha256(installer['ICON_ARCHIVE'].read_bytes()).hexdigest())
        if self.args.dry_run:
            print(f'  Would apply {len(changes)} theme/panel paths.')
            return
        panel_service = self.run('systemctl', '--user', 'stop', 'plasma-plasmashell.service', check=False)
        if panel_service.returncode:
            raise ValueError('Plasma shell could not be stopped safely; rerun after sign-out.')
        try:
            backup = installer['apply'](changes, installer['ICON_ARCHIVE'])
            print(f'  KDE rollback backup: {backup}')
        finally:
            self.run('systemctl', '--user', 'start', 'plasma-plasmashell.service')
        self.run('plasma-apply-colorscheme', 'Z0Monochrome')

    def shortcuts(self):
        if self.desktop != 'kde':
            return
        for group, key, value in [
            ('plasmashell', 'activate application launcher', 'none,Meta\\tAlt+F1,Activate Application Launcher'),
            ('plasmashell', 'next activity', 'Meta+A,none,Walk through activities'),
            ('plasmashell', 'previous activity', 'Meta+Shift+A,none,Walk through activities (Reverse)'),
            ('kwin', 'Window Operations Menu', 'none,Alt+F3,Window Menu'),
            ('services][org.kde.krunner.desktop', '_launch', 'Meta\\tSearch\\tAlt+Space'),
            ('org_kde_powerdevil', 'Decrease Screen Brightness', 'Monitor Brightness Down\\tAlt+F2,Monitor Brightness Down,Decrease Screen Brightness'),
            ('org_kde_powerdevil', 'Increase Screen Brightness', 'Monitor Brightness Up\\tAlt+F3,Monitor Brightness Up,Increase Screen Brightness'),
        ]:
            self.kwrite('kglobalshortcutsrc', group, key, value)
        self.kde_reload()

    def terminal(self):
        if not shutil.which('fish'):
            if self.live:
                print('  Fish is unavailable in this live image; keeping the terminal startup shell.')
            else:
                self.step('Fish', lambda: self.packages('fish'))
        fish = shutil.which('fish')
        self.fonts()
        self.copy(KDE / 'config/fish/functions/fish_prompt.fish', CONFIG / 'fish/functions/fish_prompt.fish')
        self.write(CONFIG / 'fish/conf.d/z0-os.fish', 'set -gx VOLTA_HOME "$HOME/.volta"\nfish_add_path "$VOLTA_HOME/bin" "$HOME/.local/bin" "$HOME/Android/Sdk/platform-tools"\n')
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

    def flatpak(self, app, remote='flathub'):
        if not self.args.dry_run and not shutil.which('flatpak'):
            self.packages('flatpak')
        self.run('flatpak', 'remote-add', '--user', '--if-not-exists', 'flathub', 'https://flathub.org/repo/flathub.flatpakrepo')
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
        package = input('Local downloaded .rpm or .deb path (enter to defer): ').strip()
        if not package:
            raise ValueError(f'{name} deferred')
        path = Path(package).expanduser().resolve()
        if not path.is_file() or path.suffix not in ('.rpm', '.deb'):
            raise ValueError('A downloaded RPM or DEB package is required')
        self.packages(str(path))

    def docker_engine(self):
        if shutil.which('docker') and not self.args.dry_run:
            if self.run('docker', 'compose', 'version', check=False).returncode == 0:
                print('  Docker and Compose are present.')
                return
        if self.live:
            raise ValueError('Docker Engine requires an installed system')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'docker-install.sh'
            self.download('https://get.docker.com/', path)
            self.run('sudo', 'bash', path)
        self.run('sudo', 'systemctl', 'enable', '--now', 'docker')
        if self.ask('Add your account to the Docker group (takes effect after sign-in)?'):
            self.run('sudo', 'usermod', '-aG', 'docker', os.environ.get('USER') or HOME.name)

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
        import tarfile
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
            return
        if self.live:
            raise ValueError('Docker Desktop requires an installed system')
        if self.manager == 'dnf':
            self.run('sudo', 'dnf', 'config-manager', 'addrepo', '--from-repofile=https://download.docker.com/linux/fedora/docker-ce.repo', '--overwrite')
            self.vendor_package('https://desktop.docker.com/linux/main/amd64/docker-desktop-x86_64.rpm')
        else:
            self.vendor_manual('Docker Desktop', 'https://docs.docker.com/desktop/setup/install/linux/')

    def applications(self):
        def choice(name, action, default=True):
            if self.ask(f'Install {name}?', default):
                self.step(name, action)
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

    def development(self):
        if self.live:
            print('  System development packages and Docker are deferred until the system is installed.')
        else:
            for name, aliases in [('git', {}), ('gh', {}), ('curl', {}), ('wget', {}), ('jq', {}), ('rg', {'default': 'ripgrep'}), ('bat', {}), ('tmux', {})]:
                if not shutil.which(name) or self.args.dry_run:
                    self.step(name, lambda name=name, aliases=aliases: self.packages(aliases.get(self.manager, aliases.get('default', name))))
            if self.ask('Install Docker Engine and Compose?'):
                self.step('Docker Engine', self.docker_engine)
        if self.ask('Install Volta, Node.js and pnpm?'):
            if not shutil.which('volta') or self.args.dry_run:
                self.step('Volta', lambda: self.vendor_script('https://get.volta.sh', '--skip-setup'))
            self.step('Node.js and pnpm', lambda: self.run('volta', 'install', 'node', 'pnpm'))
        for package in ('@openai/codex', 'wrangler', 'cf', 'neon', 'workos'):
            if self.ask(f'Install {package}?'):
                self.step(package, lambda package=package: self.run('npm', 'install', '-g', package))
        if self.ask('Install Antigravity CLI?'):
            self.step('Antigravity CLI', lambda: self.vendor_script('https://antigravity.google/cli/install.sh'))
        if self.ask('Install Claude Code?', False):
            self.step('Claude Code', lambda: self.vendor_script('https://claude.ai/install.sh'))
        if not self.args.dry_run and not self.args.yes and shutil.which('git') and self.ask('Configure Git identity?', False):
            for key in ('user.name', 'user.email'):
                value = input(f'{key} (enter to keep current): ').strip()
                if value:
                    self.run('git', 'config', '--global', key, value)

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
        if not self.live and self.manager == 'dnf' and any(name == 'Read Aloud' for name, _ in self.failed):
            if self.ask('Install missing Read Aloud runtime dependencies and retry?'):
                dependencies = ['python3-gobject', 'at-spi2-core', 'pulseaudio-utils', 'espeak-ng', 'glib2', 'gdk-pixbuf2']
                if self.desktop == 'kde':
                    dependencies.extend(['python3-cairo', 'gtk4', 'gtk4-layer-shell'])
                def retry():
                    self.packages(*dependencies)
                    self.read_aloud()
                    self.failed[:] = [(name, error) for name, error in self.failed if name != 'Read Aloud']
                self.step('Read Aloud retry', retry)
        if self.desktop == 'gnome':
            for uuid in ('blur-my-shell@aunetx', 'ClipboardManger@hossamasr.com', 'appindicatorsupport@rgcjonas.gmail.com', 'launch-new-instance@gnome-shell-extensions.gcampax.github.com', 'gsconnect@andyholmes.github.io'):
                if self.ask(f'Enable {uuid}?', not self.live or not uuid.startswith('blur-my-shell')):
                    self.step(uuid, lambda uuid=uuid: self.extension(uuid))
        elif self.desktop == 'kde':
            if not shutil.which('kdeconnect-cli'):
                self.step('KDE Connect', lambda: self.packages('kdeconnect'))

    def dell(self):
        if not shutil.which('ddcutil'):
            self.packages('ddcutil')
        if self.args.dry_run:
            print('  Detect a supported Dell monitor and select its serial.')
            return
        detected = self.capture('ddcutil', 'detect')
        print(detected)
        if self.desktop == 'gnome':
            self.run('bash', ROOT / 'gnome/setup.sh', '--dell-monitor')
        elif self.desktop == 'kde':
            serial = input('Dell hardware serial from the list (enter to skip): ').strip()
            if not serial:
                return
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', serial):
                raise ValueError('Invalid monitor serial')
            helper = DATA / 'z0-os/dell-monitor-input-toggle'
            self.write(helper, (ROOT / 'kde/optional/dell-monitor-input-toggle').read_text().replace('@MONITOR_SERIAL@', serial))
            entry = (ROOT / 'kde/optional/dell-monitor-input-toggle.desktop').read_text().replace('"@MONITOR_HELPER@"', 'bash ' + shlex.quote(str(helper)))
            self.write(DATA / 'applications/dell-monitor-input-toggle.desktop', entry)
            self.kwrite('kglobalshortcutsrc', 'services][dell-monitor-input-toggle.desktop', '_launch', 'Alt+F1')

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
        import tarfile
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

    def wireless_pair(self):
        service = 'studio-' + secrets.token_hex(8)
        password = secrets.token_hex(12)
        payload = f'WIFI:T:ADB;S:{service};P:{password};;'
        qr_shown = False
        if shutil.which('qrencode'):
            subprocess.run(['qrencode', '-t', 'ANSIUTF8', payload], check=True)
            qr_shown = True
        elif self.live:
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    self.run(sys.executable, '-m', 'venv', tmp)
                    python = Path(tmp) / 'bin/python'
                    self.run(python, '-m', 'pip', 'install', '-q', 'qrcode')
                    subprocess.run([python, '-c', 'import qrcode, sys; qr = qrcode.QRCode(); qr.add_data(sys.stdin.read()); qr.print_ascii(tty=True)'], input=payload, text=True, check=True)
                    qr_shown = True
            except (OSError, subprocess.SubprocessError):
                print('  QR rendering is unavailable; using the numeric pairing code.')
        if qr_shown:
            print('On your phone: Settings → Developer options → Wireless debugging → Pair device with QR code.')
            print('Scan the QR code. Waiting up to 90 seconds for the pairing service.')
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                try:
                    services = self.capture('adb', 'mdns', 'services')
                    for line in services.splitlines():
                        fields = line.split()
                        if len(fields) >= 3 and fields[0].rstrip('.') == service and '_adb-tls-pairing._tcp' in fields[1]:
                            subprocess.run(['adb', 'pair', fields[2]], input=password + '\n', text=True, check=True, timeout=30)
                            return
                except subprocess.SubprocessError:
                    pass
                time.sleep(2)
        print('On your phone, choose Pair device with pairing code.')
        address = input('Pairing IP address and port: ').strip()
        if not address:
            raise ValueError('Pairing deferred')
        from getpass import getpass
        code = getpass('Six-digit pairing code: ')
        subprocess.run(['adb', 'pair', address], input=code + '\n', text=True, check=True, timeout=30)
        if not self.adb_devices():
            address = input('Wireless debugging IP address and port (enter to skip): ').strip()
            if address:
                self.run('adb', 'connect', address)

    def clipboard_pair(self, model):
        print(f'Open KDE Connect on {model} and keep the phone and computer on the same network.')
        device = ''
        if self.desktop == 'kde':
            self.run('kdeconnect-cli', '--refresh', check=False)
            self.run('kdeconnect-cli', '--list-available', check=False)
            device = input('KDE Connect device ID (enter to open settings): ').strip()
            if device:
                self.run('kdeconnect-cli', '--device', device, '--pair')
            else:
                subprocess.Popen(['systemsettings', 'kcm_kdeconnect'], start_new_session=True)
        elif self.desktop == 'gnome':
            subprocess.Popen(['gnome-extensions', 'prefs', 'gsconnect@andyholmes.github.io'], start_new_session=True)
        input('Accept pairing on both devices, then press Enter. ')
        if self.desktop == 'gnome':
            self.gsconnect_clipboard()
        elif self.desktop == 'kde':
            if not device:
                self.run('kdeconnect-cli', '--list-devices')
                device = input('Paired KDE Connect device ID: ').strip()
            self.kdeconnect_clipboard(device)
        print('On the phone, enable Clipboard sync in KDE Connect plugin settings.')
        print('Copy a short test string on each device, then paste on the other. Android may require tapping Send clipboard.')
        if not self.ask('Is pairing and two-way clipboard sharing verified?', False):
            self.failed.append((f'{model} clipboard', 'Pairing or clipboard verification pending'))

    def kdeconnect_clipboard(self, device):
        if not re.fullmatch(r'[A-Za-z0-9_]+', device):
            raise ValueError('Invalid KDE Connect device ID')
        endpoint = ('gdbus', 'call', '--session', '--dest', 'org.kde.kdeconnect', '--object-path', f'/modules/kdeconnect/devices/{device}', '--method')
        if 'true' not in self.capture(*endpoint, 'org.kde.kdeconnect.device.isPaired'):
            raise ValueError('KDE Connect has not confirmed pairing')
        self.run(*endpoint, 'org.kde.kdeconnect.device.setPluginEnabled', 'kdeconnect_clipboard', 'true')
        config = CONFIG / 'kdeconnect' / device / 'kdeconnect_clipboard/config'
        self.backup_file(config)
        self.run('kwriteconfig6', '--file', config, '--group', 'General', '--key', 'autoShare', 'true')
        self.run('gdbus', 'emit', '--session', '--object-path', f'/kdeconnect/{device}/kdeconnect_clipboard', '--signal', 'org.kde.kdeconnect.config.configChanged')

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

    def phone(self):
        if self.args.dry_run:
            print('  Locate ADB, scrcpy and qrencode. Detect or pair phones using a QR code; enable phone integration and verify clipboard.')
            return
        if not shutil.which('adb'):
            self.step('ADB', self.install_adb)
        if not shutil.which('scrcpy'):
            self.step('scrcpy', self.install_scrcpy)
        if not shutil.which('qrencode') and not self.live:
            self.step('qrencode', lambda: self.packages('qrencode'))
        if not shutil.which('adb') or not shutil.which('scrcpy'):
            raise ValueError('ADB and current scrcpy are required for phone setup')
        if self.args.yes:
            raise ValueError('Phone pairing needs an interactive walkthrough; rerun without --yes')
        self.run('adb', 'start-server')
        if self.desktop == 'gnome':
            self.step('GSConnect', lambda: self.extension('gsconnect@andyholmes.github.io'))
        elif self.desktop == 'kde' and not shutil.which('kdeconnect-cli'):
            self.step('KDE Connect', lambda: self.packages('kdeconnect'))
        devices = self.adb_devices()
        if not devices or self.ask('Pair another Android phone?', False):
            while True:
                self.wireless_pair()
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    paired = self.adb_devices()
                    if paired.keys() - devices.keys():
                        devices.update(paired)
                        break
                    time.sleep(2)
                else:
                    address = input('Wireless debugging connection IP and port (enter to skip): ').strip()
                    if address:
                        self.run('adb', 'connect', address)
                        devices.update(self.adb_devices())
                if not self.ask('Pair another phone?', False):
                    break
        if not devices:
            raise ValueError('No authorized ADB devices found')
        for serial, (model, _) in devices.items():
            print(f'  {model} ({serial})')
            if self.desktop == 'kde' and not shutil.which('kdeconnect-cli'):
                print('  KDE Connect is unavailable; continuing with ADB and mirroring.')
            else:
                self.step(f'{model} clipboard', lambda model=model: self.clipboard_pair(model))
        choices = list(devices)
        primary = choices[0]
        if len(choices) > 1:
            for index, serial in enumerate(choices, 1):
                print(f'{index}. {devices[serial][0]}')
            answer = input('Choose the primary phone for the widget and application search [1]: ').strip()
            if answer:
                index = int(answer) - 1
                if not 0 <= index < len(choices):
                    raise ValueError('Invalid primary phone selection')
                primary = choices[index]
        self.write(CONFIG / 'z0-os/phones.json', json.dumps({'primary': primary, 'devices': {serial: model for serial, (model, _) in devices.items()}}, indent=2))
        self.install_phone(primary)
        print('Use the Z0 Phone widget to mirror/search the primary phone. Rerun phone setup to switch devices.')

    def install_phone(self, serial):
        if self.desktop == 'kde':
            self.run('python3', ROOT / 'kde/optional/phone-widget/install.py', '--phone-serial', serial)
        elif self.desktop == 'gnome':
            installer = runpy.run_path(str(ROOT / 'kde/optional/phone-widget/install.py'))
            plan = installer['build_runner_plan'](CONFIG, DATA, serial)
            self.write(CONFIG / 'phone-runner/settings.json', plan['config', 'phone-runner/settings.json'])
            self.run('bash', ROOT / 'gnome/setup.sh', '--phone')

    def execute(self):
        print(f'Z0 OS — {self.desktop.upper()} — {"live session" if self.live else "installed system"}')
        if self.args.dry_run:
            print('Preview only')
        elif self.live:
            print('Live session: automatically applying accessibility settings only.')
        else:
            print('Setup runs as your desktop user; system packages may request sudo.')
        stages = [('accessibility', 'Accessibility', self.accessibility), ('appearance', 'Desktop appearance', self.appearance), ('shortcuts', 'Keyboard shortcuts', self.shortcuts), ('terminal', 'Terminal and Fish', self.terminal), ('applications', 'Everyday applications', self.applications), ('development', 'Development tools', self.development), ('integrations', 'Desktop integrations', self.integrations), ('monitor', 'Dell monitor', self.dell), ('phone', 'Phone pairing and mirroring', self.phone)]
        if self.live:
            stages = stages[:1]
            print('All remaining setup, including Read Aloud installation, is deferred until the OS is installed.')
        for key, name, action in stages:
            if not self.live and self.args.only and key not in self.args.only:
                continue
            default = key != 'monitor' or bool(self.args.only)
            self.stage(name, action, default, automatic=self.live)
        print('\nSetup summary')
        for name in self.done:
            print(f'  {"Previewed" if self.args.dry_run else "Visited"}: {name}')
        for name, error in self.failed:
            print(f'  Pending: {name}: {error}')
        if self.backup:
            print(f'  Settings backup: {self.backup}')
        if self.live:
            print('Live accessibility setup finished. Rerun after installing the OS for the full walkthrough.')
        else:
            print('Account sign-ins are deferred. Some integrations and shortcuts may require signing out and back in.')
        return 1 if self.failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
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
    except (KeyboardInterrupt, EOFError):
        print('\nSetup paused. Rerun to continue.')
        return 130


if __name__ == '__main__':
    sys.exit(main())
