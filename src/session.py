#!/usr/bin/python3
"""Private Steam home and IPC; not a security boundary between hostile users."""
from contextlib import nullcontext
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import vdf

sys.path.insert(0,str(Path(__file__).resolve().parent))
from work_tools import SHARED_PATHS, SHARED_WRITABLE_PATHS

# CLI account sharing is explicitly authorized for this station.
# Browser cookies, conversation stores and the principal Maestri canvas stay private.

HOME = Path.home()
BASE = Path(os.environ.get('DUOOMARCHY_DATA', HOME / '.local/share/duoomarchy'))
CONFIG = Path(os.environ.get('DUOOMARCHY_CONFIG', HOME / '.config/duoomarchy/config.json'))
SKILL_DIRS = ('.claude/skills', '.grok/skills', '.codex/skills')

def share_machine_skills(private_home, host_home):
    """Link hub skills into the station CLIs. Accounts, sessions and cloud sync stay private."""
    hub = Path(host_home) / '.agents' / 'skills'
    if not hub.is_dir():
        return 0
    linked = 0
    live = {p.name for p in hub.iterdir() if (p.is_dir() or p.is_symlink()) and p.name != 'synced' and not p.name.startswith('.')}
    for relative in SKILL_DIRS:
        dest = Path(private_home) / relative
        if dest.is_symlink():
            continue
        dest.mkdir(parents=True, exist_ok=True)
        for name in live:
            link = dest / name
            target = hub / name
            if link.is_symlink() and link.readlink() == target:
                linked += 1
                continue
            if link.exists() and not link.is_symlink():
                continue
            if link.is_symlink():
                link.unlink()
            link.symlink_to(target)
            linked += 1
        for link in list(dest.iterdir()):
            if not link.is_symlink():
                continue
            target = link.readlink()
            if target.parent == hub and link.name not in live:
                link.unlink()
    return linked

def write_mapped_identity(directory, session_uid):
    for filename, host_id in (('passwd', os.getuid()), ('group', os.getgid())):
        lines = []
        for line in (Path('/etc') / filename).read_text().splitlines():
            fields = line.split(':')
            if len(fields) > 3 and fields[2] == str(host_id):
                fields[2] = str(session_uid)
                if filename == 'passwd':
                    fields[3] = str(session_uid)
            lines.append(':'.join(fields))
        (directory / filename).write_text('\n'.join(lines) + '\n')


def command(home, runtime, env, work=False, identity=None, cs2_wayland=False):
    private_uid = identity[0] if identity else os.getuid()
    private_runtime = Path(f'/run/user/{private_uid}')
    args = ['bwrap', '--die-with-parent', '--unshare-pid', '--unshare-ipc', '--unshare-uts',
            '--hostname', 'duoomarchy-player2', '--dev-bind', '/', '/', '--proc', '/proc',
            '--tmpfs', '/tmp',
            '--tmpfs', '/dev/shm', '--tmpfs', '/dev/input', '--bind', str(home), str(HOME),
            '--tmpfs', '/run', '--dir', str(private_runtime / 'pulse'),
            '--bind', str(runtime / 'pulse/native'), str(private_runtime / 'pulse/native')]
    if identity:
        uid, directory = identity
        args += [
            '--unshare-user', '--uid', str(uid), '--gid', str(uid),
            '--ro-bind', str(directory / 'passwd'), '/etc/passwd',
            '--ro-bind', str(directory / 'group'), '/etc/group',
        ]
    # Preserve the resolver behind the host's /etc/resolv.conf symlink.
    resolver = Path('/etc/resolv.conf').resolve()
    if resolver.is_file():
        if resolver.is_relative_to('/run'):
            args += ['--ro-bind', str(resolver.parent), str(resolver.parent)]
            upstream = resolver.with_name('resolv.conf')
            if identity and resolver.name == 'stub-resolv.conf' and upstream.is_file():
                args += ['--ro-bind', str(upstream), str(resolver)]
        else:
            args += ['--ro-bind', str(resolver), '/etc/resolv.conf']
    system_bus = Path('/run/dbus/system_bus_socket')
    if system_bus.exists():args += ['--ro-bind', str(system_bus), str(system_bus)]
    values = {'HOME': str(HOME), 'XDG_RUNTIME_DIR': str(private_runtime),
              'XDG_CONFIG_HOME': str(HOME / '.config'), 'XDG_DATA_HOME': str(HOME / '.local/share'),
              'XDG_CACHE_HOME': str(HOME / '.cache'), 'XDG_CURRENT_DESKTOP': 'Hyprland',
              'PULSE_SERVER': f'unix:{private_runtime}/pulse/native',
              'PATH': f'{HOME}/.local/bin:/usr/share/omarchy/bin:{HOME}/.local/share/duoomarchy-host-bin:{HOME}/.local/share/mise/shims:/usr/local/bin:/usr/bin:/bin',
              'XDG_STATE_HOME': str(HOME / '.local/state'), 'OMARCHY_PATH': '/usr/share/omarchy',
              'ENABLE_GAMESCOPE_WSI': '0', 'JOGARDUO_FPS': env.get('JOGARDUO_FPS', '144'), 'PULSE_PROP': 'duoomarchy.session=player2', 'DXVK_MAX_COMPILER_THREADS': '2'}
    if cs2_wayland:
        values['JOGARDUO_CS2_WAYLAND']='1'
    for key in ('PULSE_SINK','PULSE_SOURCE'):
        if env.get(key):values[key]=env[key]
    if not work:
        args += ['--bind', '/tmp/.X11-unix', '/tmp/.X11-unix']
    if work or cs2_wayland:
        socket_name=env.get('GAMESCOPE_WAYLAND_DISPLAY', '')
        socket_path=runtime/socket_name if socket_name.startswith('gamescope-') and Path(socket_name).name==socket_name else None
        if not socket_path or not socket_path.exists():
            raise ValueError('Socket Wayland da estação ausente; não usar o desktop principal.')
        args += ['--bind',str(socket_path),str(private_runtime/socket_name)]
        values['WAYLAND_DISPLAY']=socket_name
    if work:
        args += ['--bind',str(HOME),str(HOME/'Compartilhado')]
        for relative in SHARED_PATHS:
            source=HOME/relative
            if source.exists():args += ['--ro-bind',str(source),str(HOME/relative)]
        for relative in SHARED_WRITABLE_PATHS:
            source=HOME/relative
            if source.exists():args += ['--bind',str(source),str(HOME/relative)]
        host_bin=HOME/'.local/bin'
        if host_bin.is_dir():args += ['--ro-bind',str(host_bin),str(HOME/'.local/share/duoomarchy-host-bin')]
        pipewire=runtime/'pipewire-0'
        if pipewire.exists():args += ['--bind',str(pipewire),str(private_runtime/'pipewire-0')]
        tools=HOME/'.local/share/mise'
        if tools.exists():args += ['--ro-bind',str(tools),str(tools)]
        work_lib=Path(env.get('DUOOMARCHY_WORK_LIB',str(BASE/'runtime/lib')))
        if work_lib.is_dir():
            args += ['--ro-bind',str(work_lib),str(HOME/'.local/share/duoomarchy-work-lib')]
        agents=HOME/'.agents'
        if agents.exists():args += ['--ro-bind',str(agents),str(HOME/'.agents')]
        args += ['--dir','/run/host-user']
        for name in ('agent-bench','hypr'):
            source=runtime/name
            if source.exists():args += ['--bind',str(source),str(Path('/run/host-user')/name)]
        bus=runtime/'bus'
        if bus.exists():args += ['--bind',str(bus),'/run/host-user/bus']
        # An inherited Maestri/jcode identity belongs to the principal station.
        for key in env:
            if key.startswith(('MAESTRI_', 'JCODE_')):args += ['--unsetenv',key]
        values['XDG_DATA_DIRS']=f'{HOME}/Compartilhado/.local/share:/usr/local/share:/usr/share'
        values['XDG_SESSION_TYPE']='wayland';values['DUOOMARCHY_MODE']='work'
        values['DUOOMARCHY_WORKSPACES']=env.get('DUOOMARCHY_WORKSPACES','9')
        values['DUOOMARCHY_STARTUP']=env.get('DUOOMARCHY_STARTUP','menu')
        values['DUOOMARCHY_HOST_SIGNATURE']=env.get('HYPRLAND_INSTANCE_SIGNATURE','')
        values['DUOOMARCHY_NAME']=env.get('DUOOMARCHY_NAME','Segunda estação')
        args += ['--unsetenv','DISPLAY','--unsetenv','HYPRLAND_CONFIG',
                 '--unsetenv','UWSM_MANAGED','--unsetenv','UWSM_FINALIZE_VARNAMES']
    for key, value in values.items(): args += ['--setenv', key, value]
    for key in ('DBUS_SESSION_BUS_ADDRESS', 'WAYLAND_DISPLAY', 'XAUTHORITY',
                'HYPRLAND_INSTANCE_SIGNATURE', 'GAMESCOPE_WAYLAND_DISPLAY',
                'LIBGL_ALWAYS_SOFTWARE', 'GALLIUM_DRIVER', 'VK_DRIVER_FILES', 'VK_ICD_FILENAMES'):
        if key=='WAYLAND_DISPLAY' and (work or cs2_wayland):continue
        args += ['--unsetenv', key]
    args += ['--chdir', str(HOME), '--', 'dbus-run-session', '--']
    return args

CS2_WAYLAND_LAUNCH = (
    'env -u SDL_IM_MODULE -u GTK_IM_MODULE -u QT_IM_MODULE -u XMODIFIERS '
    'SDL_VIDEO_DRIVER=wayland SDL_VIDEODRIVER=wayland SDL_VIDEO_WAYLAND_ALLOW_LIBDECOR=0 '
)


def install_launch_options(home, cs2_wayland=False):
    # Steam is not running: our parent holds the profile lock for its whole lifetime.
    for path in (home / '.local/share/Steam/userdata').glob('*/config/localconfig.vdf'):
        with path.open() as f: data = vdf.load(f)
        node = data
        for key in ('UserLocalConfigStore', 'Software', 'Valve', 'Steam', 'apps'):
            node = node.setdefault(key, {})
        overwatch = node.setdefault('2357570', {})
        wrapper = str(HOME / '.local/bin/duoomarchy-overwatch')
        old = overwatch.get('LaunchOptions', '')
        if not old.strip() or old.startswith(wrapper + ' '):
            overwatch['LaunchOptions'] = wrapper + ' %command%'
        cs2 = node.get('730', {})
        options = cs2.get('LaunchOptions', '')
        if cs2_wayland and not options.startswith(CS2_WAYLAND_LAUNCH):
            if '%command%' not in options:
                options = ('%command% ' + options).rstrip()
            node.setdefault('730', {})['LaunchOptions'] = CS2_WAYLAND_LAUNCH + options
        elif not cs2_wayland and options.startswith(CS2_WAYLAND_LAUNCH):
            options = options.removeprefix(CS2_WAYLAND_LAUNCH)
            if options == '%command%':
                cs2.pop('LaunchOptions')
            else:
                cs2['LaunchOptions'] = options
        elif old.strip() and not old.startswith(wrapper + ' '):
            continue
        tmp = path.with_suffix('.duo.tmp')
        with tmp.open('w') as f: vdf.dump(data, f, pretty=True)
        tmp.chmod(0o600)
        tmp.replace(path)

def main():
    if len(sys.argv) < 2 or sys.argv[1] != '2':
        sys.exit('Only player 2 is isolated. Use the normal desktop Steam for player 1.')
    home = BASE / 'player2'
    home.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (home / '.duo-profile.lock').open('a') as lock:
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: sys.exit('The second Steam profile is already open.')
        work=len(sys.argv)>2 and sys.argv[2]=='work'
        if work:share_machine_skills(home, HOME)
        runtime = Path(os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}'))
        config = json.loads(CONFIG.read_text())
        player = config['players'][1]
        cs2_wayland = not work and player.get('cs2_wayland', False)
        if not work:install_launch_options(home, cs2_wayland)
        network_uid = None if work else player.get('steam_network_uid')
        identity_dir = TemporaryDirectory(prefix='duoomarchy-identity-') if network_uid else nullcontext()
        with identity_dir as directory:
            identity = None
            if directory is not None:
                identity = (int(network_uid), Path(directory))
                write_mapped_identity(identity[1], identity[0])
            args = command(home, runtime, os.environ, work=work, identity=identity, cs2_wayland=cs2_wayland)
            gpu = player.get('gpu_name', '')
            if gpu:
                pos = args.index('--')
                args[pos:pos] = ['--setenv', 'DXVK_FILTER_DEVICE_NAME', gpu]
            child = sys.argv[3:] if work else sys.argv[2:]
            if not child:
                executable = 'duoomarchy-work-desktop' if work else 'duoomarchy-session-control'
                child = [str(HOME / '.local/bin' / executable)]
            if identity:
                # Keep native Steam game IPC in the network namespace of the second client.
                args = ['pasta', '--config-net', '--no-pidns', '--no-map-gw',
                        '-t', 'none', '-u', 'none', '-T', 'none', '-U', 'none', '--', *args]
            return subprocess.run(args + child).returncode

if __name__ == '__main__': sys.exit(main())
