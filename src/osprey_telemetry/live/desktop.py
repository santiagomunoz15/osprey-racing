"""Native CAN3 session controls, receiver monitoring and post-run review."""
import json
import math
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time
import webbrowser

try:
    import tkinter as tk
    from tkinter import filedialog, ttk
except ImportError:
    raise SystemExit('Tk support is missing. See Desktop launcher setup in docs/setup.md.') from None

from .can3 import CHANNELS
from .channel_health import ChannelHealth
from .connection_quality import GAP_SECONDS, format_connection, summarize_connection
from .desktop_widgets import AMBER, BG, BLUE, CYAN, LINE, MUTED, PANEL, RED, TEXT, Log, Theme, brand
from .launcher import SessionController, SetupError, session_name
from .pixel import status_icon
from .run_report import build_report

BAUD = 115200
COUNTERS = ('received', 'written', 'invalid', 'dropped')
COUNTER_PATTERN = re.compile(r'(received|written|invalid|dropped)=(\d+)', re.I)


class TelemetryApp:
    def __init__(self, window, project):
        self.window = window
        self.controller = SessionController(project)
        self.phase = 'idle'
        self.started = None
        self.connected = False
        self.closing = False
        self.devices = {}
        self.health = {}
        self.health_at = 0
        self.quality_path = self.pending_quality = self.summary = None
        self.review_busy = False

        window.title('Osprey Racing · Telemetry')
        self.ui = Theme(window)
        self.logo = brand(window, project / 'data/images/logo.png', self.ui.px(205))
        self._header(project / 'data/images')
        self._footer()
        self.tabs = ttk.Notebook(window)
        self.tabs.pack(fill='both', expand=True)
        self.tabs.enable_traversal()
        self.counts = {key: tk.StringVar(window, '0') for key in COUNTERS}
        self.receiving = tk.StringVar(window)
        self.strips = []
        self._setup_tab(self._page('Telemetry Setup'))
        self._health_tab(self._page('Channel health'))
        self._upload_tab(self._page('Upload runs'))
        self._quality_tab(self._page('Connection quality'))
        self._dashboards()

        window.protocol('WM_DELETE_WINDOW', self.close)
        self.refresh_ports()
        self.set_phase('idle')
        self.tick()
        self.window.after(100, self.poll)

    def _header(self, artwork):
        ui = self.ui
        bar = tk.Frame(self.window, bg=BG, height=ui.px(112))
        bar.pack(fill='x')
        try:
            # Nearest-neighbor steps of half a pixel keep the horizon in view at 125% DPI.
            scene = tk.PhotoImage(master=self.window, file=artwork / 'circuit.png')
            zoom = ui.px(4)
            self.circuit = scene.zoom(zoom).subsample(2) if zoom % 2 else scene.zoom(zoom // 2)
            ui.label(bar, '', image=self.circuit).place(relx=0.5, x=-ui.px(55), rely=1, anchor='s')
            # The sky may be cropped at fractional DPI. Fit the D14 in the
            # visible area above the curb, sampling directly at display size.
            sprite = tk.PhotoImage(master=self.window, file=artwork / 'd14.png')
            available = min(self.circuit.height(), ui.px(112)) - ui.px(12)
            car = sprite.subsample(math.ceil(sprite.height() / available))
            x = (self.circuit.width() - car.width()) // 2
            y = self.circuit.height() - ui.px(12) - car.height()
            self.window.tk.call(self.circuit, 'copy', car, '-to', x, y)
        except tk.TclError:
            pass
        if self.logo:
            ui.label(bar, '', image=self.logo).place(x=ui.edge, y=ui.px(12))
        else:
            ui.pixel(bar, 'Osprey Racing', TEXT, 'title').place(x=ui.edge, y=ui.px(22))
        title = tk.Frame(bar, bg=BG, padx=ui.px(5), pady=ui.px(4))
        title.place(x=ui.edge - ui.px(5), y=ui.px(62))
        ui.pixel(title, 'CAN3', BLUE, 'title').pack(side='left')
        ui.pixel(title, 'Telemetry', TEXT, 'title').pack(side='left', padx=(ui.px(10), 0))

        self.action = ttk.Button(bar, command=self.session_action)
        self.action.place(relx=1, x=-ui.edge, y=ui.px(49), width=ui.px(204), height=ui.px(50), anchor='e')
        clock = tk.Frame(bar, bg=BG, padx=ui.px(10), pady=ui.px(7),
                         highlightbackground=LINE, highlightthickness=2)
        clock.place(relx=1, x=-ui.edge - ui.px(220), y=ui.px(49), anchor='e')
        self.state_label = ui.label(clock, '')
        self.state_label.pack(pady=(0, ui.px(9)))
        self.elapsed = tk.StringVar(self.window, '00:00:00')
        ui.readout(clock, self.elapsed).pack()

    def _footer(self):
        ui = self.ui
        bar = tk.Frame(self.window, bg=PANEL, padx=ui.edge, pady=ui.px(9))
        bar.pack(side='bottom', fill='x')
        ui.label(bar, f'USB   /   {BAUD} baud', color=MUTED).pack(side='right')
        ui.pixel(bar, '>', BLUE).pack(side='left', padx=(0, ui.px(9)))
        self.status = ui.label(bar, 'Close Arduino Serial Monitor before starting a session.', color=MUTED)
        self.status.pack(side='left', fill='x', expand=True, padx=(0, ui.gap))
        self.status.bind('<Configure>', lambda event: self.status.configure(wraplength=event.width))

    def _page(self, title):
        ui = self.ui
        page = tk.Frame(self.tabs, bg=BG, padx=ui.edge, pady=ui.gap)
        self.tabs.add(page, text=title, image=(ui.image(title, MUTED), 'selected',
                                             ui.image(title), 'active', ui.image(title, CYAN)))
        return page

    def _dashboards(self):
        # Keep both links in the free space to the right of the notebook tabs.
        links = tk.Frame(self.window, bg=BG)
        links.place(in_=self.tabs, relx=1, x=-self.ui.edge, y=self.ui.px(10), anchor='ne')
        self.dashboards = []
        for key, title in [('live', 'Live dashboard'), ('recorded', 'Recorded runs')]:
            button = self.ui.button(links, title + ' ↗', lambda item=key: self.open_dashboard(item), 'Link.TButton')
            button.pack(side='left', padx=(self.ui.px(6), 0))
            self.dashboards.append(button)

        def fit_links(event):
            short = event.width < self.ui.px(1020)
            label = 'Live ↗' if short else 'Live dashboard ↗'
            if self.dashboards[0]['text'] != label:
                self.ui.button_face(self.dashboards[0], label, 'Link.TButton')
        self.tabs.bind('<Configure>', fit_links)

    def _metrics(self, page):
        ui = self.ui
        bar = ui.panel(page)
        bar.pack(fill='x', pady=(0, ui.gap))
        for col, key in enumerate(COUNTERS):
            box = tk.Frame(bar, bg=PANEL)
            box.grid(row=0, column=col, sticky='ew', padx=(ui.pad if col else 0, ui.pad))
            bar.columnconfigure(col, weight=1, uniform='counter')
            ui.pixel(box, ('↓ ', '▣ ', '! ', '× ')[col] + key, MUTED).pack(anchor='w', pady=(0, ui.px(10)))
            ui.readout(box, self.counts[key], (BLUE, CYAN, TEXT, TEXT)[col],
                       warning=(None, None, AMBER, RED)[col]).pack(anchor='w')
            tk.Frame(bar, bg=LINE, width=2).grid(row=0, column=col, sticky='nse')
        box = tk.Frame(bar, bg=PANEL)
        box.grid(row=0, column=4, padx=(ui.pad, 0), sticky='ew')
        ui.pixel(box, 'Live channels', MUTED).pack(anchor='w', pady=(0, ui.px(10)))
        ui.readout(box, self.receiving).pack(side='left')
        strip = tk.Canvas(box, bg=PANEL, width=ui.px(len(CHANNELS) * 5), height=ui.px(19),
                          highlightthickness=0)
        strip.pack(side='left', padx=(ui.gap, 0))
        for i, cid in enumerate(CHANNELS):
            strip.create_rectangle(ui.px(5*i), 0, ui.px(5*i + 3), ui.px(19), fill=LINE,
                                   outline='', tags=f'channel{cid}')
        self.strips.append(strip)

    def _setup_tab(self, page):
        ui = self.ui
        self._metrics(page)
        row = tk.Frame(page, bg=BG)
        row.pack(fill='x', pady=(0, ui.gap))
        row.columnconfigure(0, weight=11, uniform='setup')
        row.columnconfigure(1, weight=10, uniform='setup')
        fields = ui.panel(row)
        fields.grid(row=0, column=0, sticky='nsew', padx=(0, ui.gap))
        fields.columnconfigure((0, 1), weight=1, uniform='fields')
        ui.pixel(fields, 'Session details', BLUE, 'title').grid(row=0, column=0, columnspan=2, sticky='w')
        self.location = tk.StringVar(self.window, 'shop')
        self.driver = tk.StringVar(self.window, 'no-driver')
        self.entries = []
        for col, (title, value) in enumerate([('Location', self.location), ('Driver', self.driver)]):
            margin = (ui.px(7), 0) if col else (0, ui.px(7))
            ui.pixel(fields, title, MUTED).grid(row=1, column=col, sticky='w', padx=margin,
                                                pady=(ui.px(15), ui.px(8)))
            entry = ttk.Entry(fields, textvariable=value, width=1, font=ui.body)
            entry.grid(row=2, column=col, sticky='ew', padx=margin)
            value.trace_add('write', self.preview_name)
            self.entries.append(entry)
        ui.pixel(fields, 'Receiver serial port', MUTED).grid(
            row=3, column=0, columnspan=2, sticky='w', pady=(ui.px(15), ui.px(8)))
        self.ports = ttk.Combobox(fields, state='readonly', width=1, font=ui.body)
        self.ports.grid(row=4, column=0, columnspan=2, sticky='ew')
        self.ports.bind('<<ComboboxSelected>>', lambda _: self.indicate('port', 'Unchecked'))
        ui.pixel(fields, 'Session name / Eastern time', MUTED).grid(
            row=5, column=0, columnspan=2, sticky='w', pady=(ui.px(15), ui.px(8)))
        self.preview = tk.StringVar(self.window)
        ui.label(fields, self.preview, width=1).grid(row=6, column=0, columnspan=2, sticky='ew')

        systems = ui.panel(row)
        systems.grid(row=0, column=1, sticky='nsew')
        systems.columnconfigure(1, weight=1)
        ui.pixel(systems, 'System status', BLUE, 'title').grid(row=0, column=0, columnspan=2, sticky='w')
        self.check = ui.button(systems, 'Check setup', self.check_setup)
        self.check.grid(row=0, column=2, sticky='ew')
        fields.rowconfigure(0, minsize=self.check.winfo_reqheight())
        self.indicators = {}
        self.system_buttons = []
        for i, (key, title, action, callback) in enumerate([
                ('port', 'USB receiver', 'Refresh ports', self.refresh_ports),
                ('docker', 'Docker engine', 'Open Docker', self.launch_docker),
                ('services', 'Grafana + InfluxDB', 'Start services', self.open_services)], 1):
            systems.rowconfigure(i, weight=1, minsize=ui.px(54))
            tk.Frame(systems, bg=LINE, height=2).grid(row=i, column=0, columnspan=3, sticky='new',
                                                      pady=(ui.px(6) if i == 1 else 0, 0))
            icon = status_icon(self.window, key, ui.px(2))
            badge = ui.label(systems, '', image=icon)
            badge.image = icon
            badge.grid(row=i, column=0, padx=(0, ui.px(14)), pady=(ui.px(5), 0))
            description = tk.Frame(systems, bg=PANEL)
            description.grid(row=i, column=1, sticky='w', pady=(ui.px(5), 0))
            ui.label(description, title).pack(anchor='w')
            self.indicators[key] = ui.label(description, '■ Unchecked', color=MUTED)
            self.indicators[key].pack(anchor='w', pady=(ui.px(4), 0))
            button = ui.button(systems, action, callback)
            button.grid(row=i, column=2, sticky='ew', pady=(ui.px(5), 0))
            self.system_buttons.append(button)
        self.log = Log(page, ui, 'Receiver log', 'Receiver messages will appear here when capture starts.')
        self.log.pack(fill='both', expand=True)

    def _health_tab(self, page):
        ui = self.ui
        self._metrics(page)
        bar = tk.Frame(page, bg=BG)
        bar.pack(fill='x', pady=(0, ui.px(10)))
        self.channel_summary = tk.StringVar(self.window)
        ui.label(bar, self.channel_summary, font=ui.bold, color=CYAN).pack(side='left')
        self.filter = tk.StringVar(self.window)
        search = ttk.Entry(bar, textvariable=self.filter, font=ui.body, width=18)
        search.pack(side='right')
        ui.pixel(bar, 'Filter channels', MUTED).pack(side='right', padx=ui.px(10))
        self.filter.trace_add('write', self.render_health)
        ui.label(page, f'Rates average {ChannelHealth.window:g} s   ·   Stale after {ChannelHealth.stale_after:g} s'
                 '   ·   Raw values show unsigned / signed counts before scaling', color=MUTED).pack(
                     side='bottom', anchor='w', pady=(ui.px(10), 0))
        self.channel_table = ui.table(page, [('id', 'CAN ID', 90), ('channel', 'Channel', 190),
            ('state', 'Status', 110), ('hz', 'Hz', 75), ('age', 'Last seen', 100),
            ('count', 'Frames', 115), ('raw', 'Raw U / S', 155)])

    def _upload_tab(self, page):
        ui = self.ui
        controls = ui.panel(page)
        controls.pack(fill='x', pady=(0, ui.gap))
        heading = tk.Frame(controls, bg=PANEL)
        heading.pack(fill='x')
        ui.pixel(heading, 'Upload runs', BLUE, 'title').pack(side='left')
        self.upload_progress = tk.StringVar(self.window)
        ui.label(heading, self.upload_progress, color=CYAN, font=ui.bold).pack(side='right')
        ui.label(controls, 'Select one or more completed JSONL files from Drive or this computer. '
                 'Each run keeps its session and timestamps.', color=MUTED, wraplength=ui.px(790)).pack(
                     anchor='w', pady=(ui.px(5), ui.gap))
        self.choose_upload = ui.button(controls, 'Add files…', self.add_recordings)
        self.choose_upload.pack(side='left')
        self.remove_upload = ui.button(controls, 'Remove selected', self.remove_recordings)
        self.remove_upload.pack(side='left', padx=ui.gap)
        self.clear_upload = ui.button(controls, 'Clear queue', lambda: self.remove_recordings(clear=True))
        self.clear_upload.pack(side='left')
        self.upload = ui.button(controls, 'Upload to InfluxDB', self.start_upload, 'Primary.TButton')
        self.upload.pack(side='right')
        body = tk.Frame(page, bg=BG)
        body.pack(fill='both', expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=3)
        body.rowconfigure(1, weight=2)
        queue_frame = tk.Frame(body, bg=BG)
        queue_frame.grid(row=0, column=0, sticky='nsew', pady=(0, ui.gap))
        self.upload_table = ui.table(queue_frame, [('file', 'Recording', 430), ('folder', 'Folder', 205),
                                                   ('state', 'Status', 145)])
        for tag, color in [('Queued', MUTED), ('Uploading', BLUE), ('Complete', CYAN),
                           ('Failed', RED), ('Cancelled', AMBER)]:
            self.upload_table.tag_configure(tag, foreground=color)
        self.upload_table.bind('<<TreeviewSelect>>', self.upload_selection)
        self.upload_log = Log(body, ui, 'Upload log', 'Validation and upload results will appear here.')
        self.upload_log.grid(row=1, column=0, sticky='nsew')

    def _quality_tab(self, page):
        ui = self.ui
        controls = ui.panel(page)
        controls.pack(fill='x', pady=(0, ui.gap))
        bar = tk.Frame(controls, bg=PANEL)
        bar.pack(fill='x', pady=(0, ui.px(10)))
        ui.pixel(bar, 'Connection quality', BLUE, 'title').pack(side='left')
        self.save_report = ui.button(bar, 'Save report…', self.save_run_report, 'Primary.TButton')
        self.save_report.pack(side='right')
        self.copy_summary = ui.button(bar, 'Copy summary', self.copy_quality)
        self.copy_summary.pack(side='right', padx=ui.px(10))
        self.choose_quality = ui.button(bar, 'Choose recording…', self.choose_recording)
        self.choose_quality.pack(side='right')
        self.quality_status = tk.StringVar(self.window, 'Stop a session or choose a completed JSONL recording to review reception.')
        ui.label(controls, self.quality_status, color=MUTED, wraplength=ui.px(790)).pack(anchor='w')
        self.details = tk.StringVar(self.window)
        ui.label(page, self.details, font=ui.body, color=BLUE, width=1).pack(fill='x', pady=(0, ui.px(10)))
        ui.label(page, f'Rates cover the first to last CAN3 sample. Gaps include silence over {GAP_SECONDS:g} s '
                 'at either end of that span.\nReceive gaps alone cannot establish packet loss or signal strength.',
                 color=MUTED).pack(side='bottom', anchor='w', pady=(ui.px(10), 0))
        self.quality_table = ui.table(page, [('id', 'CAN ID', 90), ('channel', 'Channel', 190),
            ('count', 'Samples', 110), ('hz', 'Avg Hz', 95), ('gaps', 'Gaps', 95),
            ('longest', 'Longest silence', 160)])

    def message(self, text, color=TEXT):
        self.status.configure(text=text, fg=color)

    def indicate(self, key, value):
        color = {'Ready': CYAN, 'Connected': CYAN, 'Available': CYAN, 'Starting…': BLUE,
                 'No port': AMBER, 'Reconnecting': AMBER, 'Unavailable': RED}.get(value, MUTED)
        if key == 'port':
            self.connected = value == 'Connected'
        self.indicators[key].configure(text='■ ' + value, fg=color)

    def refresh_ports(self):
        try:
            from serial.tools.list_ports import comports
            found = list(comports())
        except ImportError:
            self.message('Install serial support with pip install -e ".[gui]"', RED)
            found = []
        except OSError as error:
            self.message(f'Could not list serial ports. {error}', RED)
            found = []
        self.devices = {f'{item.device} — {item.description}': item.device for item in found
                        if 'bluetooth' not in (item.device + item.description).lower()
                        and not item.device.endswith('/cu.BLTH')}
        previous = self.ports.get()
        self.ports.configure(values=list(self.devices))
        self.ports.set(previous if previous in self.devices else next(iter(self.devices), 'Connect USB and refresh ports'))
        self.indicate('port', 'Unchecked' if self.devices else 'No port')

    def preview_name(self, *_):
        if self.phase == 'idle':
            try:
                self.preview.set(session_name(self.location.get(), self.driver.get()))
            except SetupError:
                self.preview.set('Use letters, numbers and hyphens.')

    def run(self, operation, *args):
        try:
            operation(*args)
        except SetupError as error:
            self.message(str(error), RED)
            return False
        self.set_phase('checking')
        self.message('Checking setup…')
        return True

    def session_action(self):
        if self.phase != 'idle':
            self.stop_session()
            return
        if self.run(self.controller.start, self.devices.get(self.ports.get(), ''), BAUD,
                    self.location.get(), self.driver.get()):
            self.health.clear()
            self.elapsed.set('00:00:00')
            self.log.path.set('')
            for count in self.counts.values():
                count.set('0')
            self.render_health()

    def check_setup(self):
        self.run(self.controller.check, self.devices.get(self.ports.get(), ''), BAUD)

    def open_services(self, dashboard=None):
        self.run(self.controller.start_services, dashboard)

    def open_dashboard(self, dashboard):
        if self.phase == 'recording':
            self.controller.open_dashboard(dashboard)
        else:
            self.open_services(dashboard)

    def stop_session(self):
        try:
            self.controller.stop()
        except OSError:
            self.closing = False
            self.message('Could not request stop. Keep this window open and check the receiver log.', RED)

    def launch_docker(self):
        try:
            if sys.platform == 'darwin':
                subprocess.Popen(['/usr/bin/open', '-a', 'Docker'])
            elif os.name == 'nt':
                path = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Docker/Docker/Docker Desktop.exe'
                subprocess.Popen([str(path)])
            else:
                self.message('Start the Docker engine using your system tools, then check setup again.')
                return
            self.message('Docker Desktop requested. Wait for its engine, then check setup or start.')
        except OSError:
            self.message('Could not open Docker Desktop. Open it manually, then retry.', RED)

    def set_phase(self, phase):
        self.phase = phase
        idle = phase == 'idle'
        recording = phase == 'recording'
        if recording:
            self.started = time.monotonic()
        elif idle and self.started is not None:
            self.update_time()
            self.started = None
            self.indicate('port', 'Stopped')
        text, style, color = {
            'idle': ('▶ Start session', 'Primary.TButton', MUTED),
            'recording': ('■ Stop & save', 'Stop.TButton', CYAN),
            'stopping': ('Stopping…', 'TButton', AMBER),
        }.get(phase, ('Cancel', 'TButton', AMBER))
        self.state_label.configure(text=phase.upper(), image=self.ui.image('● ' + phase, color))
        self.ui.button_face(self.action, text, style, 'title')
        self.action.configure(state='disabled' if phase == 'stopping' else 'normal')
        for widget in (*self.entries, *self.system_buttons, self.check, self.choose_upload):
            widget.configure(state='normal' if idle else 'disabled')
        self.ports.configure(state='readonly' if idle else 'disabled')
        self.upload_controls()
        for button in self.dashboards:
            button.configure(state='normal' if idle or recording else 'disabled')
        self.review_controls()
        self.render_health()

    def update_time(self):
        seconds = int(time.monotonic() - self.started)
        self.elapsed.set(f'{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}')

    def tick(self):
        self.preview_name()
        if self.started is not None:
            self.update_time()
            self.render_health()
        self.window.after(500, self.tick)

    def render_health(self, *_):
        live = self.started is not None
        elapsed = max(0, time.monotonic() - self.health_at)
        fresh = stale = 0
        query = self.filter.get().lower().strip()
        table = self.channel_table
        visible = []
        for cid, channel in CHANNELS.items():
            row = self.health.get(cid, {})
            age = row.get('age')
            if age is not None and live:
                age += elapsed
            if age is None:
                state, color = 'No data', RED if live else LINE
            elif not live:
                state, color = 'Stopped', LINE
            elif age > ChannelHealth.stale_after:
                state, color = 'Stale', AMBER
                stale += 1
            else:
                state, color = 'Receiving', CYAN
                fresh += 1
            for strip in self.strips:
                strip.itemconfigure(f'channel{cid}', fill=color)
            raw = row.get('raw')
            hz = row['hz'] if live and age is not None and age < ChannelHealth.window else 0
            values = (f'0x{cid:03X}', channel['name'], state, f'{hz:.1f}',
                      '—' if age is None else f'{age:.1f}s', row.get('count', 0),
                      '—' if raw is None else f'{raw[0]} / {raw[1]}')
            item = str(cid)
            if not table.exists(item):
                table.insert('', 'end', iid=item)
            table.item(item, values=values, tags=(state if live else 'Stopped',))
            if query in ' '.join(values[:3]).lower():
                visible.append(item)
        table.set_children('', *visible)
        total = len(CHANNELS)
        self.receiving.set(f'{fresh} / {total}')
        if not visible:
            self.channel_summary.set('No matching channels')
        elif live:
            self.channel_summary.set(f'{fresh} receiving   ·   {stale} stale   ·   {total - fresh - stale} unseen')
        elif self.health:
            self.channel_summary.set('Capture stopped · Last session')
        else:
            self.channel_summary.set(f'Waiting for capture · {total} channels')

    def append_log(self, line):
        if line.startswith('CHANNEL_HEALTH '):
            try:
                rows = json.loads(line.split(' ', 1)[1])
                self.health = {row['can_id']: row for row in rows}
                self.health_at = time.monotonic()
                self.render_health()
                return
            except (ValueError, TypeError, KeyError, IndexError):
                self.health = {}
                line = 'WARNING  Could not read channel health update.'
        self.log.append(line)
        if 'Local recording: ' in line:
            self.log.path.set(line.split('Local recording: ', 1)[1])
        if 'USB connected:' in line:
            self.indicate('port', 'Connected')
            if not self.controller.cancel.is_set():
                self.message('Receiver connected. Waiting for telemetry…')
        elif 'USB unavailable' in line:
            self.indicate('port', 'Reconnecting')
            if not self.controller.cancel.is_set():
                self.message('Receiver disconnected. Waiting for the selected USB port to return.', AMBER)
        counts = {key.lower(): value for key, value in COUNTER_PATTERN.findall(line)}
        if len(counts) == len(COUNTERS):
            for key, value in counts.items():
                self.counts[key].set(value)
            if self.connected and not self.controller.cancel.is_set() and int(counts['written']):
                self.message('Recording to InfluxDB and the local recovery file.', CYAN)
        if 'ERROR ' in line:
            self.message(line.split('ERROR ', 1)[1], RED)
        pending = re.search(r'unwritten queued points=(\d+)', line)
        if pending and int(pending[1]):
            self.log.append(f'WARNING  {pending[1]} buffered points may need replay from the local recording.')

    def add_recordings(self):
        files = filedialog.askopenfilenames(parent=self.window, title='Choose completed recordings',
                                            filetypes=[('Telemetry recordings', '*.jsonl')])
        if not files:
            return
        existing = {Path(name) for name in self.upload_table.get_children()}
        for name in files:
            path = Path(name)
            if path not in existing:
                existing.add(path)
                self.upload_table.insert('', 'end', iid=str(path), tags=('Queued',),
                                         values=(path.name, path.parent.name, 'Queued'))
        self.upload_controls()

    def remove_recordings(self, clear=False):
        table = self.upload_table
        table.delete(*(table.get_children() if clear else table.selection()))
        self.upload_controls()

    def upload_selection(self, event=None):
        selected = self.upload_table.selection()
        self.remove_upload.configure(state='normal' if self.phase == 'idle' and selected else 'disabled')
        self.upload_log.path.set(selected[0] if len(selected) == 1 else '')

    def upload_controls(self):
        files = self.upload_table.get_children()
        states = [self.upload_table.set(path, 'state') for path in files]
        complete = states.count('Complete')
        failed = states.count('Failed')
        summary = f'{complete} / {len(files)} complete' if files else 'No files queued'
        if failed:
            summary += f'   ·   {failed} failed'
        self.upload_progress.set(summary)
        idle = self.phase == 'idle'
        self.clear_upload.configure(state='normal' if idle and files else 'disabled')
        self.upload.configure(state='normal' if idle and complete < len(files) else 'disabled')
        label = 'Retry unfinished' if failed or 'Cancelled' in states else 'Upload to InfluxDB'
        self.ui.button_face(self.upload, label, 'Primary.TButton')
        self.upload_selection()

    def start_upload(self):
        table = self.upload_table
        pending = tuple(path for path in table.get_children() if table.set(path, 'state') != 'Complete')
        if self.run(self.controller.upload_recordings, pending):
            for path in pending:
                table.set(path, 'state', 'Queued')
                table.item(path, tags=('Queued',))
            self.upload_controls()

    def choose_recording(self):
        path = filedialog.askopenfilename(parent=self.window, title='Choose a completed recording',
                    filetypes=[('Telemetry recordings', '*.jsonl'), ('All files', '*')])
        if path:
            self.analyze_quality(path)

    def review_controls(self):
        available = self.phase == 'idle' and not self.review_busy
        self.choose_quality.configure(state='normal' if available else 'disabled')
        for widget in (self.save_report, self.copy_summary):
            widget.configure(state='normal' if available and self.summary else 'disabled')

    def analyze_quality(self, path):
        if self.review_busy:
            self.pending_quality = path
            return
        self.quality_path = self.summary = None
        self.details.set('')
        self.quality_table.delete(*self.quality_table.get_children())
        self.quality_status.set(f'Analyzing {Path(path).name}…')
        self.review_task('analyze recording', path, lambda: summarize_connection(path))

    def save_run_report(self):
        source = self.quality_path
        if not source:
            return
        target = filedialog.asksaveasfilename(parent=self.window, title='Save post-run report',
                    defaultextension='.html', initialfile=Path(source).stem + '-report.html',
                    filetypes=[('HTML report', '*.html')])
        if not target:
            return
        if Path(target).suffix.lower() != '.html' or Path(target).resolve() == Path(source).resolve():
            self.quality_status.set('Choose a separate file ending in .html for the report.')
            return

        def save():
            Path(target).write_text(build_report(source), encoding='utf-8')

        self.quality_status.set('Preparing report…')
        self.review_task('save report', target, save)

    def review_task(self, action, path, work):
        self.review_busy = True
        self.review_controls()

        def worker():
            try:
                result = work()
            except Exception as error:
                self.controller.emit('review_error', f'Could not {action}. {error}')
            else:
                self.controller.emit('review_done', (path, result))

        threading.Thread(target=worker, daemon=True).start()

    def show_summary(self, path, summary):
        self.quality_path = path
        self.summary = summary
        rows = summary['channels']
        seen = sum(bool(row['count']) for row in rows.values())
        self.quality_status.set(Path(path).name)
        self.details.set(f"{summary['duration_seconds']:.1f} s observed   /   {seen} of {len(rows)} channels seen"
                         f"   /   {summary['source']}   /   {summary['session']}")
        for cid, row in rows.items():
            rate = '—' if row['rate_hz'] is None else f"{row['rate_hz']:.2f}"
            gap = '—' if row['longest_seconds'] is None else f"{row['longest_seconds']:.1f} s"
            tag = 'No data' if not row['count'] else 'Stale' if row['gaps'] else 'Receiving'
            self.quality_table.insert('', 'end', tags=(tag,), values=(
                f'0x{cid:03X}', CHANNELS[cid]['name'], row['count'] or 'No data', rate,
                '—' if row['gaps'] is None else row['gaps'], gap))

    def copy_quality(self):
        self.window.clipboard_clear()
        self.window.clipboard_append(format_connection(self.summary))
        self.message('Connection summary copied to the clipboard.')

    def handle_event(self, kind, value):
        if kind == 'state':
            self.set_phase(value)
        elif kind == 'status':
            self.message(value)
        elif kind in ('error', 'warning'):
            self.message(value, RED if kind == 'error' else AMBER)
            self.log.append(kind.upper() + '  ' + value)
        elif kind in self.indicators:
            self.indicate(kind, value)
        elif kind == 'dashboard_url':
            webbrowser.open(value)
        elif kind == 'session':
            self.preview.set(value)
        elif kind == 'log':
            self.append_log(value)
        elif kind == 'upload_log':
            self.upload_log.append(value)
        elif kind == 'upload_file':
            path, state = value
            self.upload_table.set(path, 'state', state)
            self.upload_table.item(path, tags=(state,))
            if state == 'Uploading':
                self.upload_table.see(path)
            self.upload_controls()
        elif kind == 'recording_closed':
            if not self.closing:
                self.analyze_quality(value)
        elif kind in ('review_done', 'review_error'):
            self.review_busy = False
            if kind == 'review_error':
                self.quality_status.set(value)
            else:
                path, summary = value
                if summary is None:
                    self.quality_status.set(f'Report saved to {path}')
                else:
                    self.show_summary(path, summary)
            self.review_controls()
            if self.pending_quality and not self.closing:
                path, self.pending_quality = self.pending_quality, None
                self.analyze_quality(path)

    def poll(self):
        # Yield to Tk between bursts, including during a stream of receiver errors.
        for _ in range(100):
            try:
                event = self.controller.events.get_nowait()
            except queue.Empty:
                break
            self.handle_event(*event)
        if self.closing and not self.controller.active and not self.review_busy:
            self.window.destroy()
            return
        self.window.after(100, self.poll)

    def close(self):
        if self.controller.active or self.review_busy:
            self.closing = True
            if self.controller.active:
                self.stop_session()
        else:
            self.window.destroy()


def main(root=None):
    if os.name == 'nt':
        # Give the launcher its own taskbar identity instead of grouping it with Python.
        import ctypes
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('OspreyRacing.Telemetry')
        except (AttributeError, OSError):
            pass
    window = tk.Tk()
    app = TelemetryApp(window, Path(root) if root else Path(__file__).resolve().parents[3])
    try:
        window.mainloop()
    finally:
        if app.controller.active:
            app.controller.stop()


if __name__ == '__main__':
    main()
