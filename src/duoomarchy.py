#!/usr/bin/python3
"""Keep the native desktop and start a private second Omarchy session."""
import fcntl
import json
import math
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HOME=Path.home()
BASE=Path(os.environ.get('DUOOMARCHY_DATA', HOME/'.local/share/duoomarchy'))
CONFIG=Path(os.environ.get('DUOOMARCHY_CONFIG', HOME/'.config/duoomarchy/config.json'))
RUNTIME=Path(f'/run/user/{os.getuid()}')
RUN=RUNTIME/os.environ.get('DUOOMARCHY_RUNTIME','duoomarchy')
BIN=BASE/'runtime/bin/gamescope'
SERVICE=os.environ.get('DUOOMARCHY_SERVICE','duoomarchy.service')
MODE_FILE=RUN/'requested-mode'
APP_PREFIX=os.environ.get('DUOOMARCHY_APP_ID','duoomarchy')
DUO_WORKSPACE='name:jogarduo-player2'

def run(args,check=True,**kw):
    return subprocess.run([str(x) for x in args],capture_output=True,text=True,check=check,**kw)

def normalize_config(c):
    """Migrate old profiles in memory while keeping the stored file human-readable."""
    defaults={'gamepad':'','extra_devices':[],'mouse_native_dpi':800,'mouse_dpi':800,'sink':'','source':'',
              'sink_volume':100,'source_volume':100,'fps':120,'resolution':'native',
              'scaler':'fit','filter':'linear','backend':'wayland','gpu':'','gpu_name':'',
              'internal_workspaces':9,'startup':'menu'}
    for p in c.get('players',[]):
        for key,value in defaults.items():p.setdefault(key,value.copy() if isinstance(value,list) else value)
    c.setdefault('version',2)
    return c

def config(): return normalize_config(json.loads(CONFIG.read_text()))
def session_environment():
    env=os.environ.copy()
    env.update(DUOOMARCHY_DATA=str(BASE),DUOOMARCHY_CONFIG=str(CONFIG))
    return env

def active(): return run(['systemctl','--user','is-active',SERVICE],False).stdout.strip()=='active'
def monitors(): return json.loads(run(['hyprctl','-j','monitors']).stdout)

def gpu_nodes():
    """Return Gamescope Vulkan selectors from display controllers."""
    result=[]
    try: lines=run(['lspci','-nn','-D']).stdout.splitlines()
    except (OSError,subprocess.CalledProcessError):return result
    for line in lines:
        if not re.search(r' (VGA compatible controller|3D controller|Display controller) ',line,re.I):continue
        ids=re.findall(r'\[([0-9a-fA-F]{4}):([0-9a-fA-F]{4})\]',line)
        if not ids:continue
        name=line.split(': ',1)[-1].rsplit(' [',1)[0]
        value=':'.join(ids[-1]).lower();result.append({'id':value,'label':f'{name}  ·  {value}'})
    return result

def audio_nodes(kind):
    """Return selectable PipeWire nodes without monitor-loopback sources."""
    try:
        items=json.loads(run(['pactl','--format=json','list',kind]).stdout)
    except (OSError,ValueError,subprocess.CalledProcessError):
        return []
    return [item for item in items if not item.get('name','').endswith('.monitor')]

def capability_mask(path):
    words = path.read_text().split()
    return int(words[0] + ''.join(word.zfill(16) for word in words[1:]), 16) if words else 0

def devices():
    from evdev import ecodes as e
    aliases={str(p.resolve()):str(p) for p in sorted(Path('/dev/input/by-id').glob('*event*'))}
    result=[]
    for event in sorted(Path('/sys/class/input').glob('event*')):
        try:
            sys_device=event/'device'
            name=(sys_device/'name').read_text().strip()
            phys=(sys_device/'phys').read_text().strip()
            if not phys.startswith('usb-'):
                continue
            keys=capability_mask(sys_device/'capabilities/key')
            rel=capability_mask(sys_device/'capabilities/rel')
        except FileNotFoundError:
            continue
        path=f'/dev/input/{event.name}'
        props=run(['udevadm','info','-q','property','-n',path],False).stdout.splitlines()
        kind=('gamepad' if (keys >> e.BTN_SOUTH) & 1
              else 'keyboard' if all((keys >> key) & 1 for key in (e.KEY_A,e.KEY_Z))
              else 'mouse' if (rel >> e.REL_X) & (keys >> e.BTN_LEFT) & 1 else 'aux')
        usable=bool(keys) and any(tag in props for tag in ('ID_INPUT_KEYBOARD=1','ID_INPUT_KEY=1','ID_INPUT_MOUSE=1','ID_INPUT_JOYSTICK=1'))
        result.append({'path':aliases.get(path,path),'real':path,'name':name,'phys':phys,'kind':kind,'usable':usable})
    return result

def held_devices(player):
    all_devices=devices(); chosen=[]
    roots=set()
    for kind in ('keyboard','mouse','gamepad'):
        p=player.get(kind,'')
        if kind=='gamepad' and not p:continue
        paths=[p]
        if kind=='keyboard':
            paths.extend(player.get('keyboard_alternates',{}).get(p,[]))
        candidates={str(Path(path).resolve()) for path in paths if path}
        matches=[d for d in all_devices if d['real'] in candidates and d['kind']==kind and d['usable']]
        if not matches:
            label={'keyboard':'teclado','mouse':'mouse','gamepad':'controle'}[kind]
            raise ValueError(f"{player['name']}: {label} ausente ou inválido: {p or '(não configurado)'}")
        roots.update(d['phys'].split('/input')[0] for d in matches)
    for path in player.get('extra_devices',[]):
        match=next((d for d in all_devices if d['real']==str(Path(path).resolve())),None)
        if not match or not match['usable']:raise ValueError(f"{player['name']}: periférico extra ausente/inválido: {path}")
        roots.add(match['phys'].split('/input')[0])
    for d in all_devices:
        if d['usable'] and d['phys'].split('/input')[0] in roots: chosen.append(d['real'])
    return sorted(set(chosen))

def validate(c,display=True,profiles=True,access=True):
    ps=c['players']
    if len(ps)!=2: raise ValueError('Configure exatamente dois jogadores.')
    if ps[0]['monitor']==ps[1]['monitor']: raise ValueError('Escolha monitores diferentes.')
    groups=[held_devices(p) for p in ps]
    if set(groups[0]) & set(groups[1]): raise ValueError('Os dois kits compartilham dispositivos. Escolha um kit por pessoa.')
    ms={m['name']:m for m in monitors()} if display else {}
    for p in ps:
        if not 30<=int(p['fps'])<=240: raise ValueError('FPS deve ficar entre 30 e 240.')
        if not 0<=int(p.get('sink_volume',100))<=150:raise ValueError('Volume deve ficar entre 0 e 150%.')
        if not 0<=int(p.get('source_volume',100))<=150:raise ValueError('Ganho do microfone deve ficar entre 0 e 150%.')
        if not 1<=int(p.get('internal_workspaces',9))<=9:raise ValueError('Use entre 1 e 9 workspaces internos.')
        if not 100<=int(p.get('mouse_native_dpi',800))<=42000:raise ValueError('O DPI físico deve ficar entre 100 e 42000.')
        if not 100<=int(p.get('mouse_dpi',800))<=42000:raise ValueError('O DPI desejado deve ficar entre 100 e 42000.')
        if p.get('resolution','native')!='native' and not re.fullmatch(r'\d{3,4}x\d{3,4}',p['resolution']):raise ValueError('Resolução interna inválida.')
        if p.get('scaler','fit') not in ('auto','integer','fit','fill','stretch'):raise ValueError('Encaixe de imagem inválido.')
        if p.get('filter','linear') not in ('linear','nearest','fsr','nis','pixel'):raise ValueError('Filtro de imagem inválido.')
        if p.get('startup','menu') not in ('menu','terminal','browser','none'):raise ValueError('Aplicativo inicial inválido.')
        if display:
            if p['monitor'] not in ms: raise ValueError(f"Monitor {p['monitor']} desconectado.")
            m=ms[p['monitor']]
            if m.get('mirrorOf') not in (None,'','none',-1,'-1'):
                raise ValueError(f"O monitor {p['monitor']} está espelhado. Use telas estendidas no Station.")
    for n in ((2,) if profiles else ()):
        with (BASE/f'player{n}'/'.duo-profile.lock').open('a') as handle:
            try:fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise ValueError(f'A Steam do jogador {n} já está aberta em outra sessão duo. Encerre essa sessão primeiro.')
    if ps[1].get('backend','wayland') not in ('wayland','sdl'):raise ValueError('Backend deve ser wayland ou sdl.')
    if access:
        for device in groups[1]:
            if not os.access(device,os.R_OK|os.W_OK):raise ValueError('Sem acesso ao kit da segunda estação: '+device+' (consulte docs/INSTALL.md)')
        if not os.access(BIN,os.X_OK):raise ValueError('Gamescope duo não instalado.')
    return groups,ms


def station_overlay(player, displays):
    monitor = displays.get(player['monitor'], {})
    return monitor.get('specialWorkspace', {}).get('name', '').removeprefix('special:')

def check_station_overlay(player, displays):
    overlay = station_overlay(player, displays)
    if not overlay:
        return
    message = f"O workspace {overlay} está cobrindo o monitor {player['monitor']} de {player['name']}."
    if overlay == 'scratchpad':
        message += " Use Super+S no monitor principal para trazer o scratchpad de volta."
    raise ValueError(message)

def rule(player):
    return 'hl.window_rule({name='+json.dumps(APP_PREFIX+'-2')+',match={class='+json.dumps('^'+re.escape(APP_PREFIX)+r'[.]player2$')+'},monitor='+json.dumps(player['monitor'])+',workspace='+json.dumps(DUO_WORKSPACE+' silent')+',fullscreen_state="2 2",suppress_event="fullscreen maximize activate activatefocus",no_initial_focus=true,no_focus=true,no_anim=true,content="game",idle_inhibit="always"})'

def station_guard(primary,station):
    return f"""
do
    local station_name = {json.dumps(station)}
    local primary_name = {json.dumps(primary)}
    local station_workspace = {json.dumps(DUO_WORKSPACE)}
    local active = hl.get_active_monitor()
    local last_host_monitor = active and active.name ~= station_name and active.name or primary_name
    local pending = false

    local function settle()
        pending = false
        local screen = hl.get_monitor(station_name)
        if not screen then return end

        local workspace = hl.get_workspace(station_workspace)
        if workspace and workspace.monitor == screen
            and screen.active_workspace ~= workspace then
            screen:set_workspace(workspace)
        end

        local cursor_monitor = hl.get_monitor_at_cursor()
        if cursor_monitor ~= screen and hl.get_active_monitor() ~= screen then return end
        local host = cursor_monitor ~= screen and cursor_monitor or hl.get_monitor(last_host_monitor)
        host = host or hl.get_monitor(primary_name)
        if not host or host == screen then return end

        if cursor_monitor == screen then
            local scale = host.scale or 1
            local width, height = host.width / scale, host.height / scale
            if host.transform % 2 == 1 then width, height = height, width end
            hl.dispatch(hl.dsp.cursor.move({{x = host.x + width / 2, y = host.y + height / 2}}))
        end
        if hl.get_active_monitor() == screen then
            hl.dispatch(hl.dsp.focus({{monitor = host.name}}))
        end
    end

    local function schedule()
        if pending then return end
        pending = true
        hl.timer(settle, {{type = "oneshot", timeout = 10}})
    end

    hl.on("monitor.focused", function(monitor)
        if monitor.name == station_name then
            schedule()
        else
            last_host_monitor = monitor.name
        end
    end)
    hl.on("window.open", schedule)
    hl.on("workspace.active", schedule)
    hl.on("monitor.layout_changed", schedule)
    schedule()
end
"""

def rules_config(c,ms):
    primary,station=c['players']
    monitor=ms[station['monitor']]
    # Reserve only a named workspace and only while the service owns the monitor.
    return '\n'.join((
        monitor_rule(monitor['name'],monitor_mode({**monitor,'x':ISOLATED_X,'y':0})),
        'hl.workspace_rule({workspace='+json.dumps(DUO_WORKSPACE)+',monitor='+json.dumps(station['monitor'])+'})',
        rule(station),
        'hl.window_rule({name='+json.dumps(APP_PREFIX+'-host-cs2')+
        ',match={class="^(steam_app_730|cs2|cs2[.]sh)$"},monitor='+json.dumps(primary['monitor'])+'})',
        station_guard(primary['monitor'],station['monitor']),
    ))

def write_rules(c,ms):
    target=RUN/'station-monitor.lua'
    temporary=target.with_suffix('.tmp')
    temporary.write_text(rules_config(c,ms))
    temporary.replace(target)
    run(['hyprctl','reload'])
    errors=run(['hyprctl','configerrors']).stdout.strip()
    if errors and errors!='ok':raise ValueError('Configuração Hyprland: '+errors)

def secondary_audio(player,state):
    sinks={node['name'] for node in audio_nodes('sinks')}
    requested=player.get('sink')
    if not requested or requested in sinks:
        return requested
    # The former Bluetooth headset may be disconnected after reinstall. Use the
    # Samsung's HDMI output if configured and if changing its card won't move P1.
    fallback=player.get('audio_fallback',{})
    if fallback.get('monitor') != player['monitor']:
        fallback={}
    if fallback.get('sink') in sinks:
        return fallback['sink']
    cards=json.loads(run(['pactl','--format=json','list','cards']).stdout)
    card=next((card for card in cards if card['name']==fallback.get('card')),None)
    defaults=run(['pactl','get-default-sink'],False).stdout.strip()
    profile=fallback.get('profile')
    if card and card['profiles'].get(profile,{}).get('available') and not defaults.startswith(fallback['sink'].rsplit('.',1)[0]+'.'):
        state['audio_card']={'name':card['name'],'old':card['active_profile'],'new':profile}
        save_state(state)
        run(['pactl','set-card-profile',card['name'],profile])
        for _ in range(20):
            if fallback['sink'] in {node['name'] for node in audio_nodes('sinks')}:
                return fallback['sink']
            time.sleep(.1)
    raise ValueError(f"Saída de {player['name']} indisponível: {requested}. Conecte o fone ou selecione outra saída.")

def route_secondary_audio(sink):
    if not sink:
        return
    streams = [
        stream for stream in audio_nodes('sink-inputs')
        if stream.get('properties', {}).get('duoomarchy.session') == 'player2'
    ]
    if not streams:
        return
    index = next((node['index'] for node in audio_nodes('sinks') if node['name'] == sink), None)
    if index is None:
        return
    for stream in streams:
        if stream.get('sink') != index:
            run(['pactl', 'move-sink-input', str(stream['index']), sink], False)

def pulse(*args, check=True):
    result=run(['pactl', *args], False, timeout=4)
    if check and result.returncode:
        raise ValueError(result.stderr.strip() or 'O PipeWire recusou a alteração.')
    return result.stdout.strip()

def player_streams(kind, player):
    stream_list='sink-inputs' if kind=='sink' else 'source-outputs'
    for stream in audio_nodes(stream_list):
        properties=stream.get('properties', {})
        secondary=properties.get('duoomarchy.session')=='player2'
        if player==1 and secondary:
            yield stream
        if player==0 and not secondary and any(
            properties.get(key, '').lower()=='cs2'
            for key in ('application.name', 'application.process.binary', 'node.name')
        ):
            yield stream

def audio_target(player, kind, fallback=''):
    nodes=audio_nodes(kind+'s')
    names={node['name'] for node in nodes}
    selected=player.get(kind, '')
    if not selected:
        selected=pulse('get-default-'+kind, check=False)
    if selected in names:
        return selected
    if fallback in names:
        return fallback
    return ''

def move_player_audio(kind, player, name, strict=False):
    target=next((node for node in audio_nodes(kind+'s') if node['name']==name), None)
    if target is None:
        if strict:
            raise ValueError('Dispositivo de áudio desconectado.')
        return
    stream_type='sink-input' if kind=='sink' else 'source-output'
    for stream in player_streams(kind, player):
        if stream.get(kind)!=target['index']:
            pulse('move-'+stream_type, str(stream['index']), name, check=strict)

def live_state():
    try:
        state=json.loads((RUN/'state.json').read_text())
    except (OSError, ValueError):
        return {}
    return state if state.get('phase')=='running' and active() else {}

def audio_status(player, kind, number, state):
    nodes={node['name']:node for node in audio_nodes(kind+'s')}
    names={node['index']:node['name'] for node in nodes.values()}
    live=next((names[stream[kind]] for stream in player_streams(kind, number)
               if stream.get(kind) in names), None)
    fallback=state.get('player2', {}).get(kind, '') if number==1 else ''
    if number==1 and kind=='sink' and not fallback:
        fallback=player.get('audio_fallback', {}).get('sink', '')
    name=live or audio_target(player, kind, fallback)
    return name, nodes.get(name, {})

def save_profile(number, changes, apply=None):
    with CONFIG.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        updated=config()
        updated['players'][number].update(changes)
        if not set(changes)<= {'sink', 'source', 'sink_volume', 'source_volume'}:
            validate(updated, profiles=False, access=False)
        with tempfile.NamedTemporaryFile(mode='w', dir=CONFIG.parent, delete=False) as target:
            staged=Path(target.name)
            try:
                json.dump(updated, target, indent=2, ensure_ascii=False)
                target.write('\n')
                target.flush()
                feedback=apply(updated['players'][number]) if apply else None
                staged.replace(CONFIG)
            finally:
                staged.unlink(missing_ok=True)
    return feedback

def set_audio_device(number, kind, name):
    if name and name not in {node['name'] for node in audio_nodes(kind+'s')}:
        raise ValueError('Dispositivo de áudio desconectado.')

    def apply(player):
        state=live_state()
        target=audio_target(player, kind)
        if not target:
            raise ValueError('Sem dispositivo de áudio disponível.')
        if number==1 and not state:
            return 'Salvo para a próxima sessão.'
        if number==1 and kind=='sink' and not state.get('live_audio'):
            if target!=state.get('player2', {}).get('sink'):
                return 'Salvo. Esta sessão usa a saída escolhida ao abrir o Duo.'
        if number==0 and name:
            pulse('set-default-'+kind, target)
        if number==0 or state:
            move_player_audio(kind, number, target, strict=True)
        return 'Dispositivo aplicado.'

    return save_profile(number, {kind:name}, apply)

def set_audio_volume(number, kind, value):
    if not 0<=value<=150:
        raise ValueError('Use um valor entre 0 e 150%.')

    def apply(player):
        state=live_state()
        name, _=audio_status(player, kind, number, state)
        if number==1 and not state:
            return 'Volume salvo para a próxima sessão.'
        if not name:
            raise ValueError('Sem dispositivo de áudio disponível.')
        pulse('set-'+kind+'-volume', name, f'{value}%')
        return 'Volume aplicado ao dispositivo.'

    return save_profile(number, {kind+'_volume':value}, apply)

def toggle_audio_mute(number, kind):
    state=live_state()
    if number==1 and not state:
        raise ValueError('Abra o Duo para silenciar o dispositivo desta estação.')
    name, node=audio_status(config()['players'][number], kind, number, state)
    if not name:
        raise ValueError('Sem dispositivo de áudio disponível.')
    muted=not node.get('mute', False)
    pulse('set-'+kind+'-mute', name, '1' if muted else '0')
    return 'Dispositivo silenciado.' if muted else 'Dispositivo reativado.'

def gamescope_scale(state, value=None):
    pid=state.get('player2', {}).get('pid')
    if not pid:
        return None
    descriptors=set()
    try:
        for fd in Path(f'/proc/{pid}/fd').iterdir():
            try:
                descriptors.add(os.readlink(fd))
            except FileNotFoundError:
                pass
        for entry in Path('/proc/net/unix').read_text().splitlines()[1:]:
            fields=entry.split(maxsplit=7)
            if len(fields)!=8 or f'socket:[{fields[6]}]' not in descriptors:
                continue
            path=Path(fields[7])
            if path.parent!=RUNTIME or not re.fullmatch(r'gamescope-\d+', path.name):
                continue
            env=os.environ | {'GAMESCOPE_WAYLAND_DISPLAY':str(path)}
            args=[BIN.with_name('gamescopectl'), 'duo_mouse_scale']
            if value is not None:
                args.append(f'{value:.12g}')
            result=run(args, False, env=env, timeout=2)
            match=re.search(r'JOGARDUO_SCALE=(\d+\.\d+)', result.stderr)
            return float(match[1]) if match and result.returncode==0 else None
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None

def set_mouse_dpi(number, field, value):
    def apply(player):
        scale=player['mouse_dpi']/player['mouse_native_dpi']
        applied=gamescope_scale(live_state(), scale) if number==1 else None
        if applied is not None and math.isclose(applied, scale, rel_tol=1e-6, abs_tol=1e-6):
            return 'Sensibilidade aplicada na estação.'
        return 'DPI registrado no perfil.' if number==0 else 'Salvo para a próxima sessão.'

    return save_profile(number, {field:value}, apply)

def render_size(p,m):
    if p.get('resolution','native')=='native':return int(m['width']),int(m['height'])
    width,height=p['resolution'].split('x',1);return int(width),int(height)

def gamescope_command(p,m,devices,mode):
    width,height=render_size(p,m)
    mouse_scale=int(p.get('mouse_dpi',800))/int(p.get('mouse_native_dpi',800))
    cmd=[str(BIN),'--backend',p.get('backend','wayland'),'-f','--backend-disable-keyboard','--backend-disable-mouse','-g',
         '-W',str(m['width']),'-H',str(m['height']),'-w',str(width),'-h',str(height),'-r',str(p['fps']),'-o',str(p['fps']),
         '-S',p.get('scaler','fit'),'-F',p.get('filter','linear'),'-s',f'{mouse_scale:.4f}']
    if p.get('gpu'):cmd+=['--prefer-vk-device',p['gpu']]
    reconnect_paths = {}
    for alias in p.get('reconnect_devices', []):
        path = Path(alias)
        if path.parent == Path('/dev/input/by-path') and path.is_symlink():
            reconnect_paths[str(path.resolve())] = alias
    for device in devices:
        cmd += ['--libinput-hold-dev', reconnect_paths.get(device, device)]
    if mode=='work' or p.get('cs2_wayland'):
        cmd.append('--expose-wayland')
    cmd+=['--',str(BASE/'session.py'),'2']
    if mode=='work':
        cmd.append('work')
    return cmd

def station_window():
    try:
        clients=json.loads(run(['hyprctl','-j','clients']).stdout)
    except (ValueError,subprocess.CalledProcessError):
        return None
    return next((window for window in clients if window.get('class')==APP_PREFIX+'.player2'),None)

def keep_station_reserved(p):
    """Keep the dedicated window on its assigned monitor and update its fullscreen geometry."""
    target=station_window()
    monitor=next((m for m in monitors() if m['name']==p['monitor']),None)
    if not target or not monitor:
        return
    address='address:'+target['address']
    if target.get('workspace',{}).get('name')!=DUO_WORKSPACE.removeprefix('name:') or target.get('monitor')!=monitor['id']:
        workspace=json.dumps(DUO_WORKSPACE)
        move=f'hl.dsp.window.move({{workspace={workspace},follow=false,window={json.dumps(address)}}})'
        run(['hyprctl','dispatch',move],False)
        target=station_window()
        if not target or target.get('monitor')!=monitor['id']:
            return

    # A fullscreen flag can survive an output move with the old window coordinates.
    fullscreen=target.get('fullscreen')==2 and target.get('fullscreenClient')==2
    displaced='at' in target and target['at']!=[monitor['x'],monitor['y']]
    operation='hl.dsp.window.fullscreen_state({internal=%d,client=2,action="set",layout_aware=false,window='+json.dumps(address)+'})'
    if not fullscreen:
        run(['hyprctl','dispatch',operation % 2],False)
    elif displaced:
        # Retain the client's fullscreen state as the compositor recalculates its position.
        command=f'hl.dispatch({operation % 0}); hl.dispatch({operation % 2})'
        run(['hyprctl','eval',command],False)

def reanchor_station():
    if not active():
        raise ValueError('Ative o Duo para reencaixar a segunda estação.')
    player=config()['players'][1]
    displays={m['name']:m for m in monitors()}
    check_station_overlay(player,displays)
    keep_station_reserved(player)
    screen=displays.get(player['monitor'])
    window=station_window()
    if not screen or not window or window.get('at')!=[screen['x'],screen['y']] or window.get('fullscreen')!=2:
        raise ValueError(f"Não consegui reencaixar a janela em {player['monitor']}.")
    print(f"Janela de {player['name']} reencaixada em {player['monitor']}.")

def monitor_mode(m):
    mode=f"{m['width']}x{m['height']}@{m.get('refreshRate',60):.3f},{m['x']}x{m['y']},{m['scale']}"
    return mode+(f",transform,{m['transform']}" if m.get('transform') else '')

def monitor_rule(name,mode_str):
    parts=mode_str.split(',')
    lua=f'hl.monitor({{output={json.dumps(name)},mode="{parts[0]}",position="{parts[1]}",scale={parts[2]}'
    if len(parts)>=5 and parts[3]=='transform':lua+=f',transform={parts[4]}'
    return lua+'})'

def apply_monitor(name,mode_str):
    return run(['hyprctl','eval',monitor_rule(name,mode_str)],False).returncode==0

ISOLATED_X=-20000
def reserve_station_layout(m,state):
    state['station_monitor']={'name':m['name'],'workspace':m['activeWorkspace']['id']}
    save_state(state)

def station_is_isolated(m):
    return m['x']==ISOLATED_X and m['y']==0

def isolate_station_monitor(p):
    """Recover the gap if the runtime output layout was changed."""
    m=next((m for m in monitors() if m['name']==p['monitor']),None)
    if not m or station_is_isolated(m):return
    apply_monitor(m['name'],monitor_mode({**m,'x':ISOLATED_X,'y':0}))

def save_state(s):
    RUN.mkdir(mode=0o700,parents=True,exist_ok=True)
    p=RUN/'state.tmp';p.write_text(json.dumps(s,indent=2)+'\n');p.replace(RUN/'state.json')

def send_secondary(action):
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
        client.settimeout(2)
        client.connect(str(BASE/'player2/.duoomarchy-control.sock'))
        client.sendall(json.dumps({'action':action}).encode()+b'\n')
        with client.makefile() as reply:
            result=json.loads(reply.readline(4096))
    if not result.get('ok'):
        raise ValueError(result.get('message','Comando recusado pela segunda estação.'))
    return result

def session_ready(mode):
    try:
        result=send_secondary('ping')
        return result.get('ready') and result.get('mode')==mode
    except (OSError,ValueError):
        return False

def station_return_workspace(monitor, fallback):
    result=run(['omarchy-shell','yakumy.station','status'],False,timeout=4)
    if result.returncode:
        return fallback
    try:
        station=json.loads(result.stdout)
        mapping=station['workspaceMap']
        outputs=mapping['outputs']
        if mapping.get('mode','station')=='station' and monitor in outputs:
            return (int(station['station'])-1)*len(outputs)+outputs.index(monitor)+1
    except (ValueError,KeyError,TypeError):
        pass
    return fallback

def restore():
    marker=RUN/'station-monitor.lua'
    marker.unlink(missing_ok=True)
    p=RUN/'state.json'
    if not p.exists():return
    s=json.loads(p.read_text())
    if s.get('phase')=='off':return
    if station:=s.get('station_monitor'):
        run(['hyprctl','reload'],False)
        try:
            workspace=station_return_workspace(station['name'],station['workspace'])
        except (OSError,subprocess.TimeoutExpired):
            workspace=station['workspace']
        name=json.dumps(station['name'])
        # Leave the active host monitor alone and put the released output back
        # on the current Station, which may have changed while Duo was active.
        lua=f'do local m=hl.get_monitor({name}); if m then m:set_workspace("{workspace}") end end'
        run(['hyprctl','eval',lua],False)
    if audio:=s.get('audio_card'):
        try:
            cards=json.loads(run(['pactl','--format=json','list','cards']).stdout)
            if any(c['name']==audio['name'] and c['active_profile']==audio['new'] for c in cards):
                run(['pactl','set-card-profile',audio['name'],audio['old']],False)
        except (ValueError,subprocess.CalledProcessError):
            pass
    s['phase']='off';s['stopped_at']=time.time();save_state(s)

def tune_background_compilers():
    # Only this service's game. Keep on-demand shader compilation at normal priority.
    own=Path('/proc/self/cgroup').read_text()
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit():continue
        try:
            if (proc/'comm').read_text().strip()!='Overwatch.exe':continue
            if (proc/'cgroup').read_text()!=own:continue
            for thread in (proc/'task').iterdir():
                if (thread/'comm').read_text().strip() in ('dxvk-shader-l','dxvk-cache'):
                    if os.getpriority(os.PRIO_PROCESS,int(thread.name))<10:
                        os.setpriority(os.PRIO_PROCESS,int(thread.name),10)
        except (OSError,ProcessLookupError):continue

def serve():
    RUN.mkdir(mode=0o700,parents=True,exist_ok=True)
    lock=(RUN/'lock').open('w');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    c=config();groups,ms=validate(c)
    primary,station=c['players']
    check_station_overlay(station,ms)
    mode=MODE_FILE.read_text().strip() if MODE_FILE.exists() else 'game'
    if mode not in ('game','work'):raise ValueError('Modo de sessão inválido.')
    if (RUNTIME/'tv-gaming/active').exists():raise ValueError('Desative o modo TV antes do modo duo.')
    state={'phase':'starting','mode':mode,'started_at':time.time()}
    save_state(state)
    proc=None
    stopping=False
    def stop(*_):
        nonlocal stopping
        stopping=True
    signal.signal(signal.SIGTERM,stop)
    signal.signal(signal.SIGINT,stop)
    try:
        monitor=ms[station['monitor']]
        env=session_environment()
        env['PATH']=f"{BIN.parent}:{env.get('PATH',os.defpath)}"
        sink=secondary_audio(station,state)
        source=station.get('source')
        for key,value in (('PULSE_SINK',sink),('PULSE_SOURCE',source)):
            env.pop(key,None)
            if value:env[key]=value
        if sink:
            run(['pactl','set-sink-volume',sink,f"{int(station['sink_volume'])}%"],False)
        if source and source!=primary.get('source'):
            run(['pactl','set-source-volume',source,f"{int(station['source_volume'])}%"],False)
        app_id=f'{APP_PREFIX}.player2'
        env.update(SDL_APP_ID=app_id,SDL_VIDEODRIVER='x11',SDL_VIDEO_X11_WMCLASS=app_id,
                   JOGARDUO_APP_ID=app_id,JOGARDUO_FPS=str(station['fps']),
                   JOGARDUO_RESOLUTION=station['resolution'],DUOOMARCHY_MODE=mode,
                   DUOOMARCHY_WORKSPACES=str(station['internal_workspaces']),DUOOMARCHY_STARTUP=station['startup'],
                   DUOOMARCHY_NAME=station['name'],DXVK_MAX_COMPILER_THREADS='2',__GL_SHADER_DISK_CACHE='1')
        if mode=='work':
            width,height=render_size(station,monitor)
            env['DUOOMARCHY_OUTPUT_MODE']=f"{width}x{height}@{station['fps']}"
        reserve_station_layout(monitor,state)
        write_rules(c,ms)
        for _ in range(20):
            if any(m['name']==station['monitor'] and station_is_isolated(m) for m in monitors()):
                break
            time.sleep(.05)
        else:
            raise RuntimeError(f"Hyprland não isolou a tela de {station['name']} em {station['monitor']}.")
        profile_socket=BASE/'player2/.duoomarchy-control.sock'
        profile_socket.unlink(missing_ok=True)
        with (BASE/'logs/player2.log').open('w') as log:
            proc=subprocess.Popen(gamescope_command(station,monitor,groups[1],mode),
                                  env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        state['player2']={'pid':proc.pid,'monitor':station['monitor'],'devices':groups[1],'sink':sink,'source':source}
        save_state(state)
        for _ in range(600 if mode=='work' else 250):
            if stopping or proc.poll() is not None:
                break
            # Steam's first update may run without a mapped window. Gamescope
            # initializes the exclusive kit before it launches the control server.
            if session_ready(mode) and (mode=='game' or station_window()):
                keep_station_reserved(station)
                state.update(phase='running', live_audio=True);save_state(state)
                break
            time.sleep(.1)
        if state['phase']!='running':
            if stopping:return
            raise RuntimeError(f"Sessão de {station['name']} não abriu. Consulte {BASE}/logs/player2.log")
        while not stopping and proc.poll() is None:
            if mode=='game':tune_background_compilers()
            screens=monitors()
            if not all(any(m['name']==p['monitor'] for m in screens) for p in c['players']):
                raise RuntimeError('Um dos monitores foi desconectado. Kits liberados.')
            isolate_station_monitor(station)
            keep_station_reserved(station)
            try:
                current=config()['players'][1]
                route_secondary_audio(audio_target(current, 'sink', sink))
                mic=audio_target(current, 'source', source)
                if mic:
                    move_player_audio('source', 1, mic)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                print(f'Áudio da segunda estação: {exc}', file=sys.stderr)
            time.sleep(1)
    finally:
        if proc is not None and proc.poll() is None:
            try:os.killpg(proc.pid,signal.SIGTERM)
            except ProcessLookupError:pass
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:os.killpg(proc.pid,signal.SIGKILL)
                except ProcessLookupError:pass
        restore()
        lock.close()

def start(mode='game'):
    if mode not in ('game','work'):raise ValueError('Use game ou work.')
    if active():
        current=json.loads((RUN/'state.json').read_text())
        if current.get('mode')!=mode or current.get('phase')!='running':
            raise ValueError('O Duo já está em outro modo ou está iniciando.')
        print('O Duo já está ativo.')
        return
    c=config();_,ms=validate(c,profiles=False)
    check_station_overlay(c['players'][1],ms)
    # Login windows belong to this mode and hand their profiles over to the duo service.
    for n in (1,2):
        run(['systemctl','--user','stop',f'duoomarchy-login{n}.service'],False)
    validate(config())
    RUN.mkdir(mode=0o700,parents=True,exist_ok=True);MODE_FILE.write_text(mode+'\n')
    envkeys=['DISPLAY','WAYLAND_DISPLAY','XAUTHORITY','HYPRLAND_INSTANCE_SIGNATURE']
    run(['systemctl','--user','import-environment']+[k for k in envkeys if k in os.environ])
    run(['systemctl','--user','reset-failed',SERVICE],False)
    run(['systemctl','--user','start',SERVICE])
    for _ in range(650 if mode=='work' else 300):
        time.sleep(.1)
        p=RUN/'state.json';s=json.loads(p.read_text()) if p.exists() else {}
        if s.get('phase')=='running' and active():
            label='Omarchy isolado' if mode=='work' else 'jogo'
            print(f'Modo duo ativo ({label}): seu kit permanece no Omarchy; somente o segundo kit fica isolado. Para sair: jogarduonao no seu terminal, ou Ctrl+Alt+F12 no teclado dela.');return
        if not active():break
    if active():run(['systemctl','--user','stop',SERVICE],False)
    raise RuntimeError(f'Modo duo não ficou ativo. Veja: journalctl --user -u {SERVICE} -n 40')

def login(n):
    if n!=2:
        raise ValueError('Use a Steam normal no Omarchy para o primeiro jogador.')
    start('game')

def launch_cs2():
    start('game')
    cfg=config()
    send_secondary('cs2')
    primary = cfg['players'][0]
    command = ['/usr/bin/steam', '-applaunch', '730', '+fps_max', str(primary['fps'])]
    if primary['resolution'] != 'native':
        width, height = primary['resolution'].split('x')
        command.extend(['-w', width, '-h', height, '-fullscreen'])
    run(['systemd-run', '--user', '--collect', '--quiet', '--', *command])
    print('CS2 solicitado nas duas contas Steam.')

def status():
    cfg=config()
    state={}
    try:state=json.loads((RUN/'state.json').read_text())
    except (OSError,ValueError):pass
    suffix=' — '+state.get('mode','jogo') if active() else ''
    print('Modo duo: '+('ATIVO' if active() else 'DESLIGADO')+suffix)
    for n,p in enumerate(cfg['players'],1):
        print(f"{n}. {p['name']}: {p['monitor']} — {p['fps']} FPS alvo")
        print('   Teclado:',p['keyboard']);print('   Mouse:',p['mouse'] or 'FALTA CONFIGURAR');print('   DPI:',p.get('mouse_native_dpi',800),'→',p.get('mouse_dpi',800));print('   Controle:',p.get('gamepad') or 'nenhum')
        print('   Saída:',p.get('sink') or 'padrão/Sonora');print('   Microfone:',p.get('source') or 'padrão/Sonora')
    try:
        _,ms=validate(cfg,profiles=not active())
        print('Dispositivos/configuração: OK; kit principal livre no Omarchy')
        check_station_overlay(cfg['players'][1],ms)
        if not active():
            print('Station: segunda tela reservada só durante o Duo.')
            player=cfg['players'][1]
            sinks={node['name'] for node in audio_nodes('sinks')}
            if player.get('sink') and player['sink'] not in sinks:
                fallback=player.get('audio_fallback',{}).get('sink')
                print('   Fone preferido indisponível. '+('Alternativa configurada: Samsung por HDMI.' if fallback else 'Selecione outra saída.'))
    except (ValueError,subprocess.CalledProcessError) as e:print('Pendente:',e)
    for player,home in zip(cfg['players'],(HOME,BASE/'player2')):
        apps=home/'.local/share/Steam/steamapps'
        if not (apps/'appmanifest_730.acf').is_file():
            files=apps/'common/Counter-Strike Global Offensive/game/bin/linuxsteamrt64/cs2'
            label='arquivos no SSD; confirme Instalar na Steam' if files.is_file() else 'instale pela Steam'
            print(f"   CS2 de {player['name']}: {label}.")

def configure():
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError('Abra jogarduo configurar em um terminal interativo.')
    import configurator
    configurator.launch(sys.modules[__name__])

def enter_station():
    if not active():
        raise ValueError('A estação está desligada. Execute jogarduosim.')
    reanchor_station()

def main():
    alias=Path(sys.argv[0]).name
    cmd={'jogarduosim':'on','jogarduonao':'off'}.get(alias,sys.argv[1] if len(sys.argv)>1 else 'status')
    if cmd in ('on','game'):start('game')
    elif cmd in ('work','trabalho'):start('work')
    elif cmd=='cs2':launch_cs2()
    elif cmd=='off':run(['systemctl','--user','stop',SERVICE]);run(['systemctl','--user','stop','duoomarchy-login1.service','duoomarchy-login2.service'],False);restore();MODE_FILE.unlink(missing_ok=True);print('Modo duo desligado. Kits liberados; perfis preservados.')
    elif cmd=='serve':serve()
    elif cmd=='restore':restore()
    elif cmd in ('configurar','configure'):configure()
    elif cmd in ('enter','entrar'):enter_station()
    elif cmd=='reencaixar':reanchor_station()
    elif cmd=='manager':os.execve(BASE/'manager.py',[str(BASE/'manager.py')],session_environment() | {'DUOOMARCHY_SERVICE':SERVICE,'DUOOMARCHY_RUNTIME':RUN.name,'DUOOMARCHY_COMMAND':str(BASE/Path(__file__).name)})
    elif cmd=='login':login(int(sys.argv[2]) if len(sys.argv)>2 else 2)
    elif cmd=='devices':print(json.dumps(devices(),indent=2,ensure_ascii=False))
    elif cmd in ('check','status'):status()
    else:raise ValueError('Uso: jogarduo status|configurar|login|cs2|work|devices|reencaixar; jogarduosim; jogarduonao')
if __name__=='__main__':
    try:main()
    except (ValueError,RuntimeError,subprocess.CalledProcessError,OSError) as e:
        print('Jogar duo:',e,file=sys.stderr);sys.exit(1)
