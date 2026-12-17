"""Small native desktop launcher for CAN3 capture."""
from pathlib import Path
import math
import json
import time
import os
import queue
import re
import subprocess
import sys
import threading
import webbrowser

from .launcher import SessionController, SetupError, session_name
from .can3 import CHANNELS
from .channel_health import ChannelHealth
from .connection_quality import format_connection, summarize_connection
from .run_report import build_report


def main(root=None):
    try:
        import tkinter as tk
        from tkinter import ttk, filedialog
        from tkinter.scrolledtext import ScrolledText
    except ImportError:
        raise SystemExit('Tk support is missing. See docs/setup.md (desktop launcher setup). On Homebrew Python, install the matching python-tk package.') from None
    project = Path(root) if root else Path(__file__).resolve().parents[3]
    window = tk.Tk()
    window.title('Osprey Racing · Telemetry')
    window.geometry('860x780')
    window.minsize(820, 720)
    controller = SessionController(project)
    style = ttk.Style(window)
    style.configure('Title.TLabel', font=('Helvetica', 20, 'bold'))
    style.configure('Subtitle.TLabel', foreground='#64748b')
    style.configure('Start.TButton', font=('Helvetica', 12, 'bold'))

    outer = ttk.Frame(window, padding=22)
    outer.pack(fill='both', expand=True)
    outer.columnconfigure(0, weight=1)
    outer.rowconfigure(2, weight=1)
    try:
        logo = tk.PhotoImage(master=window, file=str(project / 'data/images/logo.png'))
        scale = max(1, math.ceil(logo.width() / 650), math.ceil(logo.height() / 145))
        scale = math.ceil(scale / 0.4)
        window.logo_image = logo.subsample(scale, scale)  # Keep Tk's image alive.
        ttk.Label(outer, image=window.logo_image).grid(row=0, column=0, sticky='w')
    except tk.TclError:
        ttk.Label(outer, text='Osprey Racing', style='Title.TLabel').grid(row=0, column=0, sticky='w')
    ttk.Label(outer, text='Telemetry · Capture and review runs.', style='Subtitle.TLabel').grid(row=1, column=0, sticky='w', pady=(8, 18))

    notebook = ttk.Notebook(outer)
    notebook.grid(row=2, column=0, sticky='nsew', pady=(0, 12))
    channel_tab = ttk.Frame(notebook, padding=10)
    setup_tab = ttk.Frame(notebook, padding=10)
    upload_tab = ttk.Frame(notebook, padding=10)
    quality_tab = ttk.Frame(notebook, padding=10)
    notebook.add(setup_tab, text='Telemetry Setup')
    notebook.add(channel_tab, text='Channel health')
    notebook.add(upload_tab, text='Upload recording')
    notebook.add(quality_tab, text='Connection quality')
    notebook.select(setup_tab)
    setup_tab.columnconfigure(0, weight=1)
    setup_tab.rowconfigure(4, weight=1)

    quality_tab.columnconfigure(0, weight=1)
    quality_tab.rowconfigure(3, weight=1)
    ttk.Label(quality_tab, text='Connection quality', style='Title.TLabel').grid(row=0, column=0, sticky='w')
    ttk.Label(quality_tab, text='After capture stops, review observed channel rates and receive gaps. '
              'You can also select a completed recording from a previous run.', wraplength=700).grid(row=1, column=0, sticky='w', pady=(8, 12))
    quality_controls = ttk.Frame(quality_tab)
    quality_controls.grid(row=2, column=0, sticky='ew', pady=(0, 8))
    choose_quality = ttk.Button(quality_controls, text='Choose completed recording…')
    choose_quality.pack(side='left')
    save_report = ttk.Button(quality_controls, text='Save report…', state='disabled')
    save_report.pack(side='left', padx=(8, 0))
    quality_status = tk.StringVar(value='Stop a session or choose a recording to see its summary.')
    ttk.Label(quality_controls, textvariable=quality_status, wraplength=450).pack(side='left', padx=12)
    quality_text = ScrolledText(quality_tab, height=14, wrap='none', state='disabled', font=('Menlo', 10))
    quality_text.grid(row=3, column=0, sticky='nsew')
    quality_results = queue.Queue()
    report_results = queue.Queue()
    quality_working = False
    pending_quality = None
    quality_path = None
    report_working = False

    upload_tab.columnconfigure(0, weight=1)
    upload_tab.rowconfigure(3, weight=1)
    ttk.Label(upload_tab, text='Upload a completed recording', style='Title.TLabel').grid(row=0, column=0, sticky='w')
    ttk.Label(upload_tab, text='Choose a .jsonl file downloaded from Google Drive or synced with Drive for desktop. '
              'The original session and timestamps are preserved.', wraplength=700).grid(row=1, column=0, sticky='w', pady=(8, 12))
    upload_controls = ttk.Frame(upload_tab)
    upload_controls.grid(row=2, column=0, sticky='ew', pady=(0, 12))
    upload_controls.columnconfigure(0, weight=1)
    upload_path = tk.StringVar(value='No recording selected')
    selected_recording = None
    ttk.Label(upload_controls, textvariable=upload_path, wraplength=650).grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 8))
    choose_upload = ttk.Button(upload_controls, text='Choose recording…')
    choose_upload.grid(row=1, column=0, sticky='w')
    upload_button = ttk.Button(upload_controls, text='Upload to InfluxDB', state='disabled')
    upload_button.grid(row=1, column=1, sticky='e')
    upload_log_frame = ttk.LabelFrame(upload_tab, text='Upload log', padding=8)
    upload_log_frame.grid(row=3, column=0, sticky='nsew')
    upload_log = ScrolledText(upload_log_frame, height=10, wrap='word', state='disabled', font=('Menlo', 10))
    upload_log.pack(fill='both', expand=True)

    fields = ttk.LabelFrame(setup_tab, text='Session', padding=14)
    fields.grid(row=0, column=0, sticky='ew')
    fields.columnconfigure(0, weight=1)
    fields.columnconfigure(1, weight=1)
    location = tk.StringVar(value='shop')
    driver = tk.StringVar(value='no-driver')
    selected_port = tk.StringVar()
    preview = tk.StringVar()
    ttk.Label(fields, text='Location').grid(row=0, column=0, sticky='w')
    ttk.Label(fields, text='Driver').grid(row=0, column=1, sticky='w', padx=(16, 0))
    location_entry = ttk.Entry(fields, textvariable=location)
    location_entry.grid(row=1, column=0, sticky='ew', pady=(4, 12))
    driver_entry = ttk.Entry(fields, textvariable=driver)
    driver_entry.grid(row=1, column=1, sticky='ew', padx=(16, 0), pady=(4, 12))
    ttk.Label(fields, text='Receiver serial port').grid(row=2, column=0, sticky='w')
    ports = ttk.Combobox(fields, textvariable=selected_port, state='readonly')
    ports.grid(row=3, column=0, columnspan=2, sticky='ew', pady=(4, 10))
    ttk.Label(fields, text='Session name · Eastern time', style='Subtitle.TLabel').grid(row=4, column=0, columnspan=2, sticky='w')
    ttk.Label(fields, textvariable=preview, wraplength=720).grid(row=5, column=0, columnspan=2, sticky='w', pady=(4, 0))

    status_frame = ttk.Frame(setup_tab)
    status_frame.grid(row=1, column=0, sticky='ew', pady=12)
    docker_status = tk.StringVar(value='Docker: not checked')
    port_status = tk.StringVar(value='Port: not checked')
    ttk.Label(status_frame, textvariable=docker_status).pack(side='left')
    ttk.Label(status_frame, textvariable=port_status).pack(side='left', padx=24)
    status = tk.StringVar(value='Ready when you are. Close Arduino Serial Monitor before starting.')
    status_label = ttk.Label(outer, textvariable=status, wraplength=750)
    status_label.grid(row=3, column=0, sticky='w', pady=(0, 10))

    buttons = ttk.Frame(outer)
    buttons.grid(row=4, column=0, sticky='ew', pady=(0, 12))
    start = ttk.Button(buttons, text='Start session', style='Start.TButton')
    start.pack(side='left')
    stop = ttk.Button(buttons, text='Stop & save', state='disabled')
    stop.pack(side='left', padx=(8, 18))
    setup_buttons = ttk.Frame(setup_tab)
    setup_buttons.grid(row=2, column=0, sticky='ew', pady=(0, 12))
    check = ttk.Button(setup_buttons, text='Check setup')
    check.pack(side='left')
    refresh = ttk.Button(setup_buttons, text='Refresh ports')
    refresh.pack(side='left', padx=8)
    open_docker = ttk.Button(setup_buttons, text='Open Docker')
    open_docker.pack(side='left')

    log_frame = ttk.LabelFrame(setup_tab, text='Receiver log', padding=8)
    log_frame.grid(row=4, column=0, sticky='nsew', pady=(12, 0))
    counters = tk.StringVar(value='Received 0    Written 0    Invalid 0    Dropped 0')
    ttk.Label(channel_tab, textvariable=counters).pack(anchor='w', pady=(0, 6))
    ttk.Label(log_frame, textvariable=counters).pack(anchor='w', pady=(0, 6))
    channel_summary = tk.StringVar(value='Start a session to check all 27 channels.')
    ttk.Label(channel_tab, textvariable=channel_summary).pack(anchor='w', pady=(4, 2))
    ttk.Label(channel_tab, text='Receive Hz: last 5 seconds · stale after 2 seconds · raw values before scaling', style='Subtitle.TLabel').pack(anchor='w', pady=(0, 4))
    table_frame = ttk.Frame(channel_tab)
    table_frame.pack(fill='both', expand=True)
    columns = ('id', 'channel', 'state', 'hz', 'age', 'count', 'raw')
    channel_table = ttk.Treeview(table_frame, columns=columns, show='headings', height=10)
    for key, title, width in zip(columns,
            ('CAN ID', 'Channel', 'Status', 'Hz', 'Last seen', 'Frames', 'Raw U / S'),
            (65, 190, 90, 45, 75, 60, 115)):
        channel_table.heading(key, text=title)
        channel_table.column(key, width=width, minwidth=40, stretch=key == 'channel')
    scrollbar = ttk.Scrollbar(table_frame, orient='vertical', command=channel_table.yview)
    channel_table.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side='right', fill='y')
    channel_table.pack(side='left', fill='both', expand=True)
    for tag, color in [('Receiving', '#dcfce7'), ('Stale', '#fef3c7'), ('No data', '#fee2e2'), ('Stopped', '#e2e8f0')]:
        channel_table.tag_configure(tag, background=color, foreground='#111827')
    for cid, channel in CHANNELS.items():
        channel_table.insert('', 'end', iid=str(cid), values=(f'0x{cid:03X}', channel['name'], 'No data', '0.0', '—', 0, '—'), tags=('No data',))
    health_rows = []
    health_at = time.monotonic()
    monitoring = False

    log = ScrolledText(log_frame, height=10, wrap='word', state='disabled', font=('Menlo', 10), bg='#111827', fg='#d1d5db', insertbackground='white')
    log.pack(fill='both', expand=True)
    recording = tk.StringVar(value='Local recording path will appear after capture starts.')
    ttk.Label(outer, textvariable=recording, wraplength=750, style='Subtitle.TLabel').grid(row=5, column=0, sticky='w', pady=(8, 6))
    links = ttk.LabelFrame(setup_tab, text='Grafana + InfluxDB', padding=10)
    links.grid(row=3, column=0, sticky='ew')
    services = ttk.Button(links, text='Start Grafana + InfluxDB')
    services.pack(side='left')
    live = ttk.Button(links, text='Live dashboard')
    live.pack(side='left', padx=8)
    recorded = ttk.Button(links, text='Recorded runs')
    recorded.pack(side='left')
    service_status = tk.StringVar(value='Not checked')
    ttk.Label(links, textvariable=service_status, style='Subtitle.TLabel').pack(side='right', padx=8)

    port_devices = {}
    closing = False

    def refresh_ports():
        try:
            from serial.tools.list_ports import comports
            found = list(comports())
        except ImportError:
            status.set('Install serial support with: pip install -e ".[gui]"')
            return
        port_devices.clear()
        for item in found:
            if 'bluetooth' in (item.device + item.description).lower() or item.device.endswith('/cu.BLTH'):
                continue
            port_devices[f'{item.device} — {item.description}'] = item.device
        values = list(port_devices)
        previous = selected_port.get()
        ports['values'] = values
        selected_port.set(previous if previous in values else values[0] if values else '')
        port_status.set('Port: select and check' if values else 'Port: no USB receiver detected')

    def show_error(message):
        status_label.configure(foreground='#b91c1c')
        status.set(message)

    def analyze_quality(path):
        nonlocal quality_working, pending_quality, quality_path
        if quality_working:
            pending_quality = path
            return
        quality_working = True
        quality_path = None
        choose_quality.configure(state='disabled')
        save_report.configure(state='disabled')
        quality_status.set('Analyzing recording…')
        def work():
            try:
                result = format_connection(summarize_connection(path))
                quality_results.put((True, result, path))
            except (OSError, ValueError, KeyError, TypeError, StopIteration) as error:
                quality_results.put((False, f'Could not analyze recording: {error}', path))
            except Exception as error:
                quality_results.put((False, f'Could not analyze recording ({type(error).__name__}).', path))
        threading.Thread(target=work, daemon=True).start()

    def choose_quality_recording():
        path = filedialog.askopenfilename(parent=window, title='Choose a completed recording',
                                          filetypes=[('Telemetry recordings', '*.jsonl'), ('All files', '*')])
        if path:
            analyze_quality(path)

    def save_run_report():
        nonlocal report_working
        source = quality_path
        if not source:
            return
        target = filedialog.asksaveasfilename(parent=window, title='Save post-run report',
                    defaultextension='.html', initialfile=Path(source).stem + '-report.html',
                    filetypes=[('HTML report', '*.html')])
        if not target:
            return
        if Path(target).suffix.lower() != '.html' or Path(target).resolve() == Path(source).resolve():
            quality_status.set('Choose a separate file ending in .html for the report.')
            return
        report_working = True
        save_report.configure(state='disabled')
        choose_quality.configure(state='disabled')
        quality_status.set('Preparing report…')
        def work():
            try:
                html = build_report(source)
                Path(target).write_text(html, encoding='utf-8')
                report_results.put((True, f'Report saved: {target}'))
            except (OSError, ValueError, KeyError, TypeError, StopIteration) as error:
                report_results.put((False, f'Could not save report: {error}'))
            except Exception as error:
                report_results.put((False, f'Could not save report ({type(error).__name__}).'))
        threading.Thread(target=work, daemon=True).start()

    def choose_recording():
        nonlocal selected_recording
        path = filedialog.askopenfilename(parent=window, title='Choose a completed recording',
                                          filetypes=[('Telemetry recordings', '*.jsonl'), ('All files', '*')])
        if path:
            selected_recording = path
            upload_path.set(path)
            upload_button.configure(state='normal')

    def upload_recording():
        try:
            controller.upload_recording(selected_recording)
            status_label.configure(foreground='')
            set_state('checking')
        except SetupError as error:
            show_error(str(error))

    def inputs():
        return port_devices.get(selected_port.get(), ''), 115200

    def begin():
        nonlocal health_rows, monitoring
        try:
            device, speed = inputs()
            session_name(location.get(), driver.get())
            controller.start(device, speed, location.get(), driver.get())
            health_rows = []
            monitoring = False
            render_health()
            counters.set('Received 0    Written 0    Invalid 0    Dropped 0')
            recording.set('Waiting for the receiver to create its recording…')
            status_label.configure(foreground='')
            set_state('checking')
        except SetupError as error:
            show_error(str(error))

    def check_setup():
        try:
            controller.check(*inputs())
            status_label.configure(foreground='')
            set_state('checking')
        except SetupError as error:
            show_error(str(error))

    def open_services(dashboard=None):
        try:
            controller.start_services(dashboard)
            status_label.configure(foreground='')
            set_state('checking')
        except SetupError as error:
            show_error(str(error))

    def open_dashboard(dashboard):
        if controller.active:
            # During capture the services are already running; leave the receiver alone.
            controller.open_dashboard(dashboard)
        else:
            open_services(dashboard)

    def stop_session():
        try:
            controller.stop()
        except OSError:
            show_error('Could not request stop. Keep this window open and check the receiver log.')

    def launch_docker():
        try:
            if sys.platform == 'darwin':
                subprocess.Popen(['/usr/bin/open', '-a', 'Docker'])
            elif os.name == 'nt':
                path = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Docker/Docker/Docker Desktop.exe'
                subprocess.Popen([str(path)])
            else:
                status.set('Start the Docker engine using your system tools, then check setup again.')
                return
            status.set('Docker Desktop requested. Wait for its engine, then check setup or start.')
        except OSError:
            show_error('Could not open Docker Desktop. Open it manually, then retry.')

    def set_state(state):
        busy = state != 'idle'
        for widget in [start, check, refresh, location_entry, driver_entry]:
            widget.configure(state='disabled' if busy else 'normal')
        services.configure(state='disabled' if busy else 'normal')
        choose_upload.configure(state='disabled' if busy else 'normal')
        choose_quality.configure(state='disabled' if busy or quality_working or report_working else 'normal')
        save_report.configure(state='normal' if not busy and not quality_working and not report_working and quality_path else 'disabled')
        upload_button.configure(state='normal' if not busy and selected_recording else 'disabled')
        for button in (live, recorded):
            button.configure(state='normal' if state in ('idle', 'recording') else 'disabled')
        ports.configure(state='disabled' if busy else 'readonly')
        stop.configure(state='normal' if busy and state != 'stopping' else 'disabled')
        stop.configure(text='Stop & save' if state in ('recording', 'stopping') else 'Cancel')

    def render_health():
        rows = {row['can_id']: row for row in health_rows}
        fresh = stale = missing = 0
        for cid, channel in CHANNELS.items():
            row = rows.get(cid)
            age = None if row is None or row['age'] is None else row['age'] + max(0, time.monotonic() - health_at)
            if age is None:
                state = 'No data'
                missing += 1
            elif not monitoring:
                state = 'Stopped'
            elif age > ChannelHealth.stale_after:
                state = 'Stale'
                stale += 1
            else:
                state = 'Receiving'
                fresh += 1
            raw = '—' if row is None or row['raw'] is None else f"{row['raw'][0]} / {row['raw'][1]}"
            hz = row['hz'] if row and monitoring and age is not None and age < 5 else 0
            channel_table.item(str(cid), values=(f'0x{cid:03X}', channel['name'], state, f'{hz:.1f}',
                '—' if age is None else f'{age:.1f}s', row['count'] if row else 0, raw), tags=(state,))
        if monitoring:
            channel_summary.set(f'{fresh}/27 receiving · {stale} stale · {missing} not seen')
        else:
            channel_summary.set('Capture stopped · last session counts retained' if health_rows else 'Start a session to check all 27 channels.')

    def health_tick():
        render_health()
        window.after(500, health_tick)

    def append_log(line):
        nonlocal health_rows, health_at
        if line.startswith('CHANNEL_HEALTH '):
            try:
                health_rows = json.loads(line.split(' ', 1)[1])
                health_at = time.monotonic()
                render_health()
                return
            except (ValueError, TypeError, KeyError):
                line = 'Could not read channel health update.'
        log.configure(state='normal')
        log.insert('end', line + '\n')
        if int(log.index('end-1c').split('.')[0]) > 500:
            log.delete('1.0', '100.0')
        log.see('end')
        log.configure(state='disabled')
        if 'Local recording: ' in line:
            recording.set('Recording: ' + line.split('Local recording: ', 1)[1])
        if 'USB connected:' in line:
            port_status.set('Port: connected')
            if not controller.cancel.is_set():
                status.set('Receiver connected; waiting for telemetry…')
        elif 'USB unavailable' in line:
            port_status.set('Port: reconnecting')
            if not controller.cancel.is_set():
                status.set('Receiver disconnected; waiting for the selected USB port to return.')
        counts = dict(re.findall(r'(received|written|invalid|dropped)=(\d+)', line, re.I))
        counts = {key.lower(): value for key, value in counts.items()}
        if len(counts) == 4:
            counters.set(f'Received {counts["received"]}    Written {counts["written"]}    Invalid {counts["invalid"]}    Dropped {counts["dropped"]}')
            if not controller.cancel.is_set() and int(counts['written']):
                status.set('Recording telemetry to InfluxDB and the local recovery file.')
        if 'Drive copy failed:' in line or 'InfluxDB write rejected' in line:
            show_error(line.split('ERROR ', 1)[-1])
        if 'unwritten queued points=' in line:
            pending = int(line.rsplit('=', 1)[1])
            if pending:
                append_log(f'NOTE: {pending} buffered points may need replay from the local recording.')

    def poll():
        nonlocal monitoring, quality_working, pending_quality, quality_path, report_working
        try:
            while True:
                kind, value = controller.events.get_nowait()
                if kind == 'state':
                    if value == 'recording':
                        monitoring = True
                    elif value == 'idle':
                        monitoring = False
                    set_state(value)
                    render_health()
                elif kind == 'status':
                    status.set(value)
                elif kind == 'error':
                    show_error(value)
                    append_log('ERROR: ' + value)
                elif kind == 'warning':
                    status_label.configure(foreground='#b45309')
                    status.set(value)
                    append_log('WARNING: ' + value)
                elif kind == 'docker':
                    docker_status.set('Docker: ' + value.lower())
                elif kind == 'services':
                    service_status.set(value)
                elif kind == 'dashboard_url':
                    webbrowser.open(value)
                elif kind == 'port':
                    port_status.set('Port: ' + value.lower())
                elif kind == 'session':
                    preview.set(value)
                elif kind == 'log':
                    append_log(value)
                elif kind == 'upload_log':
                    upload_log.configure(state='normal')
                    upload_log.insert('end', value + '\n')
                    upload_log.see('end')
                    upload_log.configure(state='disabled')
                elif kind == 'recording_closed':
                    analyze_quality(value)
        except queue.Empty:
            pass
        try:
            while True:
                success, value, path = quality_results.get_nowait()
                quality_working = False
                quality_path = path if success else None
                choose_quality.configure(state='disabled' if controller.active or report_working else 'normal')
                save_report.configure(state='normal' if success and not controller.active and not report_working else 'disabled')
                quality_status.set('Summary ready.' if success else value)
                quality_text.configure(state='normal')
                quality_text.delete('1.0', 'end')
                if success:
                    quality_text.insert('1.0', value)
                quality_text.configure(state='disabled')
                if pending_quality is not None:
                    path, pending_quality = pending_quality, None
                    analyze_quality(path)
        except queue.Empty:
            pass
        try:
            while True:
                success, value = report_results.get_nowait()
                report_working = False
                quality_status.set(value)
                choose_quality.configure(state='disabled' if controller.active or quality_working else 'normal')
                save_report.configure(state='normal' if quality_path and not controller.active and not quality_working else 'disabled')
        except queue.Empty:
            pass
        if closing and not controller.active:
            window.destroy()
            return
        window.after(100, poll)

    def update_preview():
        if not controller.active:
            try:
                preview.set(session_name(location.get(), driver.get()))
            except SetupError:
                preview.set('Use letters, numbers and hyphens for location and driver.')
        window.after(1000, update_preview)

    def close():
        nonlocal closing
        if controller.active:
            closing = True
            stop_session()
        else:
            window.destroy()

    start.configure(command=begin)
    stop.configure(command=stop_session)
    check.configure(command=check_setup)
    refresh.configure(command=refresh_ports)
    open_docker.configure(command=launch_docker)
    services.configure(command=open_services)
    live.configure(command=lambda: open_dashboard('live'))
    recorded.configure(command=lambda: open_dashboard('recorded'))
    choose_upload.configure(command=choose_recording)
    upload_button.configure(command=upload_recording)
    choose_quality.configure(command=choose_quality_recording)
    save_report.configure(command=save_run_report)
    window.protocol('WM_DELETE_WINDOW', close)
    refresh_ports()
    update_preview()
    health_tick()
    window.after(100, poll)
    try:
        window.mainloop()
    finally:
        if controller.active:
            controller.stop()


if __name__ == '__main__':
    main()
