#!/usr/bin/python3
"""Edit the Duo profiles inside the current terminal."""
import curses
import locale
import subprocess
from pathlib import Path


def audio_label(node):
    description = node.get('description') or node['name']
    if '.hdmi-' in node['name'] and ' [' in description and description.endswith(']'):
        return description.rsplit(' [', 1)[1][:-1] + ' (HDMI)'
    return description


def input_label(player, kind, devices):
    path = player.get(kind)
    if not path:
        return 'Nenhum'
    aliases = player.get('keyboard_alternates', {}).get(path, []) if kind == 'keyboard' else []
    for option in [path, *aliases]:
        if device := devices.get(str(Path(option).resolve())):
            return device['name']
    return 'Indisponível · ' + Path(path).name


class Menu:
    def __init__(self, screen, duo):
        self.screen = screen
        self.duo = duo
        self.notice = ''
        self.accent = curses.A_BOLD
        curses.curs_set(0)
        screen.keypad(True)
        if curses.has_colors():
            curses.start_color()
            curses.use_default_colors()
            curses.init_pair(1, curses.COLOR_CYAN, -1)
            self.accent |= curses.color_pair(1)

    def line(self, row, text, style=0):
        height, width = self.screen.getmaxyx()
        if 0 <= row < height and width > 3:
            self.screen.addnstr(row, 2, text, width - 3, style)

    def frame(self, title, hint):
        self.screen.erase()
        height, width = self.screen.getmaxyx()
        self.line(1, 'JOGARDUO  /  ' + title, self.accent)
        self.line(2, hint, curses.A_DIM)
        self.line(height - 3, self.notice, self.accent)
        return height, width

    def choose(self, title, hint, rows, selected=0):
        if not rows:
            self.notice = 'Nenhum dispositivo disponível.'
            return None
        start = 0
        while True:
            height, _ = self.frame(title, hint)
            count = max(1, height - 8)
            start = max(0, min(start, selected), selected - count + 1)
            for position, (_, label) in enumerate(rows[start:start + count], start):
                current = position == selected
                self.line(4 + position - start, ('›  ' if current else '   ') + label,
                          curses.A_REVERSE | curses.A_BOLD if current else 0)
            more = f'{selected + 1}/{len(rows)}    ' if count < len(rows) else ''
            self.line(height - 2, more + '↑ ↓ Navegar   Enter Selecionar   Esc Voltar', curses.A_DIM)
            key = self.screen.get_wch()
            if key in ('\x1b', 'q', 'Q'):
                return None
            if key in ('\n', '\r', curses.KEY_ENTER):
                return selected
            if key in (curses.KEY_UP, 'k'):
                selected = (selected - 1) % len(rows)
            if key in (curses.KEY_DOWN, 'j'):
                selected = (selected + 1) % len(rows)
            if key == curses.KEY_PPAGE:
                selected = max(0, selected - count)
            if key == curses.KEY_NPAGE:
                selected = min(len(rows) - 1, selected + count)

    def prompt(self, title, hint, initial):
        value = str(initial)
        replace = True
        while True:
            height, _ = self.frame(title, hint)
            self.line(4, '>  ' + value + '▏', curses.A_BOLD)
            self.line(height - 2, 'Enter Aplicar   Esc Voltar', curses.A_DIM)
            key = self.screen.get_wch()
            if key == '\x1b':
                return None
            if key in ('\n', '\r', curses.KEY_ENTER):
                return value.strip()
            if key in (curses.KEY_BACKSPACE, '\x7f', '\b'):
                value = '' if replace else value[:-1]
                replace = False
            elif isinstance(key, str) and key.isprintable():
                value = key if replace else value + key
                replace = False

    def select(self, title, hint, rows, current):
        selected = next((i for i, (value, _) in enumerate(rows) if value == current), 0)
        index = self.choose(title, hint, rows, selected)
        return rows[index][0] if index is not None else None

    def profile(self, number):
        return self.duo.config()['players'][number]

    def run(self):
        selected = 0
        while True:
            players = self.duo.config()['players']
            rows = [(index, f"{p['name']}  ·  {p['monitor'] or 'sem monitor'}  ·  {p['fps']} FPS")
                    for index, p in enumerate(players)]
            state = 'Duo ativo' if self.duo.active() else 'Duo desligado'
            index = self.choose('Configurar', state + '  ·  Selecione um perfil', rows, selected)
            if index is None:
                return
            selected = index
            self.notice = ''
            self.player(rows[index][0])

    def player(self, number):
        selected = 0
        actions = [('audio', 'Áudio e microfone'), ('input', 'Periféricos e DPI'),
                   ('display', 'Tela e desempenho'), ('name', 'Nome')]
        while True:
            player = self.profile(number)
            index = self.choose(player['name'], 'Selecione o que quer ajustar', actions, selected)
            if index is None:
                return
            selected = index
            self.notice = ''
            action = actions[index][0]
            if action == 'audio':
                self.audio(number)
            elif action == 'input':
                self.inputs(number)
            elif action == 'display':
                self.display(number)
            else:
                self.edit_profile(number, 'name', 'Nome', hint='Nome usado no menu.')

    def audio(self, number):
        selected = 0
        while True:
            player = self.profile(number)
            state = self.duo.live_state()
            rows = []
            summaries = {}
            for kind, label, level in [('sink', 'Saída de áudio', 'Volume'), ('source', 'Microfone', 'Ganho')]:
                live, node = self.duo.audio_status(player, kind, number, state)
                other, _ = self.duo.audio_status(self.profile(1 - number), kind, 1 - number, state)
                connected = audio_label(node) if node else 'indisponível'
                now = number == 0 or bool(state)
                volume = (node.get('volume') or {}) if now else {}
                percent = next(iter(volume.values()), {}).get('value_percent', str(player[kind+'_volume'])+'%')
                muted = bool(node.get('mute')) and now
                shared = bool(live and live == other and state)
                summaries[kind] = (level, percent, muted, shared)
                suffix = '  ·  compartilhado' if shared else ''
                preferred = player.get(kind, '')
                if preferred and preferred != live:
                    suffix += '  ·  preferência pendente'
                rows.extend([((kind, 'device'), f'{label:<16} {connected}{suffix}'),
                             ((kind, 'volume'), f'  {level:<14} {percent}'),
                             ((kind, 'mute'), '  ' + ('Reativar' if muted else 'Silenciar') + ' ' + label.lower())])
            hint = 'Volume e mudo afetam os dois se o dispositivo for comum.'
            if number == 1 and not state:
                hint = 'As escolhas serão usadas ao abrir o Duo.'
            index = self.choose(player['name']+' / Áudio', hint, rows, selected)
            if index is None:
                return
            selected = index
            self.notice = ''
            kind, action = rows[index][0]
            try:
                if action == 'device':
                    label = 'Saída de áudio' if kind == 'sink' else 'Microfone'
                    nodes = self.duo.audio_nodes(kind+'s')
                    options = [('', 'Padrão do sistema')] + [(n['name'], audio_label(n)) for n in nodes]
                    live, _ = self.duo.audio_status(player, kind, number, state)
                    name = self.select(label, 'Escolha um dispositivo conectado.', options, live)
                    if name is not None:
                        self.notice = self.duo.set_audio_device(number, kind, name)
                elif action == 'volume':
                    label, percent, _, shared = summaries[kind]
                    hint = '0 a 150%  ·  ' + ('ajusta os dois perfis' if shared else 'ajusta este dispositivo')
                    value = self.prompt(label, hint, percent.strip('%'))
                    if value is not None:
                        self.notice = self.duo.set_audio_volume(number, kind, int(value))
                else:
                    self.notice = self.duo.toggle_audio_mute(number, kind)
            except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
                self.notice = str(exc)

    def inputs(self, number):
        selected = 0
        while True:
            player = self.profile(number)
            scale = self.duo.gamescope_scale(self.duo.live_state()) if number == 1 else None
            visible = [d for d in self.duo.devices() if d['usable']]
            by_path = {d['real']: d for d in visible}
            kinds = [('keyboard', 'Teclado'), ('mouse', 'Mouse'), ('gamepad', 'Controle')]
            rows = [(kind, f'{label:<19} ' + input_label(player, kind, by_path))
                    for kind, label in kinds]
            rows.extend([
                ('mouse_native_dpi', f"DPI físico informado    {player['mouse_native_dpi']}"),
                ('mouse_dpi', f"DPI desejado            {player['mouse_dpi']}"),
                ('extra_devices', f"Entradas extras         {len(player['extra_devices'])} selecionadas"),
            ])
            hint = 'O perfil principal registra o DPI físico do mouse.'
            if number == 1:
                hint = (f'DPI em jogo  ·  multiplicador {scale:g}×' if scale is not None
                        else 'O Gamescope aplica o DPI desejado ao abrir o Duo.')
            index = self.choose(player['name']+' / Periféricos', hint, rows, selected)
            if index is None:
                return
            selected = index
            self.notice = ''
            field = rows[index][0]
            if field == 'extra_devices':
                options = [(d['path'], ('✓  ' if d['path'] in player[field] else '   ')+d['name']+
                            '  ·  '+Path(d['path']).name) for d in visible]
                choice = self.select('Entradas extras', 'Enter alterna o dispositivo para a próxima sessão.',
                                     options, None)
                if choice is not None:
                    extras = player[field]
                    self.store(number, field, [item for item in extras if item != choice]
                               if choice in extras else [*extras, choice])
            elif field in ('mouse_dpi', 'mouse_native_dpi'):
                value = self.prompt(rows[index][1].split('    ')[0].strip(),
                                    '100 a 42000 DPI', player[field])
                if value is not None:
                    try:
                        self.notice = self.duo.set_mouse_dpi(number, field, int(value))
                    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
                        self.notice = str(exc)
            else:
                options = [(d['path'], d['name']+'  ·  '+Path(d['path']).name)
                           for d in visible if d['kind'] == field]
                if field == 'gamepad':
                    options.insert(0, ('', 'Nenhum controle'))
                self.edit_choice(number, field, dict(kinds)[field], options)

    def display(self, number):
        selected = 0
        while True:
            player = self.profile(number)
            fields = {
                'monitor': ('Monitor', [(m['name'], m.get('description', m['name'])) for m in self.duo.monitors()]),
                'resolution': ('Resolução', [(v, v) for v in ('native', '3440x1440', '2560x1440', '1920x1080', '1600x900', '1280x720')]),
                'fps': ('FPS alvo', None),
            }
            if number == 1:
                fields.update({
                    'scaler': ('Escala', [(v, v) for v in ('fit', 'fill', 'stretch', 'integer', 'auto')]),
                    'filter': ('Filtro', [(v, v) for v in ('linear', 'fsr', 'nis', 'nearest', 'pixel')]),
                    'gpu': ('GPU', [('', 'Automática')] + [(gpu['id'], gpu['label']) for gpu in self.duo.gpu_nodes()]),
                    'backend': ('Backend', [('wayland', 'Wayland'), ('sdl', 'SDL')]),
                    'internal_workspaces': ('Workspaces', None),
                    'startup': ('Ao abrir Trabalho', [('menu', 'Menu'), ('terminal', 'Terminal'),
                                                       ('browser', 'Navegador'), ('none', 'Nenhum')]),
                })
            rows = [(field, f'{label:<19} {dict(options or []).get(player[field], player[field])}')
                    for field, (label, options) in fields.items()]
            index = self.choose(player['name']+' / Tela', 'Alterações entram na próxima sessão.', rows, selected)
            if index is None:
                return
            selected = index
            self.notice = ''
            field = rows[index][0]
            label, options = fields[field]
            if options is None:
                self.edit_profile(number, field, label, int,
                                  '30 a 240 FPS' if field == 'fps' else '1 a 9 workspaces')
            else:
                self.edit_choice(number, field, label, options)

    def edit_choice(self, number, field, label, choices):
        value = self.select(label, 'Seleção vale para a próxima sessão.',
                            choices, self.profile(number).get(field))
        self.store(number, field, value)

    def edit_profile(self, number, field, label, cast=str, hint=''):
        value = self.prompt(label, hint, self.profile(number)[field])
        if value is not None:
            try:
                self.store(number, field, cast(value))
            except ValueError:
                self.notice = 'Confira o valor digitado.'

    def store(self, number, field, value):
        if value is None:
            return
        if field == 'name' and not value:
            self.notice = 'Digite um nome para o perfil.'
            return
        try:
            self.duo.save_profile(number, {field: value})
            self.notice = ('Nome salvo.' if field == 'name' else 'Salvo para a próxima sessão.')
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
            self.notice = str(exc)


def launch(duo):
    locale.setlocale(locale.LC_ALL, '')
    curses.set_escdelay(35)
    try:
        curses.wrapper(lambda screen: Menu(screen, duo).run())
    except KeyboardInterrupt:
        pass
