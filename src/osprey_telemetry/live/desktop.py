"""Small native desktop launcher for CAN3 capture."""
from pathlib import Path
import os
import queue
import re
import subprocess
import sys
import webbrowser

from .launcher import SessionController, SetupError, session_name


def main(root=None):
    try:
        import tkinter as tk
        from tkinter import ttk
        from tkinter.scrolledtext import ScrolledText
    except ImportError:
        raise SystemExit('Tk support is missing. See docs/setup.md (desktop launcher setup). On Homebrew Python, install the matching python-tk package.') from None
    project = Path(root) if root else Path(__file__).resolve().parents[3]
    window = tk.Tk()
    window.title('Osprey Racing · Telemetry')
    window.geometry('820x700')
    window.minsize(700, 600)
    controller = SessionController(project)
    style = ttk.Style(window)
    style.configure('Title.TLabel', font=('Helvetica', 20, 'bold'))
    style.configure('Subtitle.TLabel', foreground='#64748b')
    style.configure('Start.TButton', font=('Helvetica', 12, 'bold'))

    outer = ttk.Frame(window, padding=22)
    outer.pack(fill='both', expand=True)
    outer.columnconfigure(0, weight=1)
    outer.rowconfigure(6, weight=1)
    ttk.Label(outer, text='Osprey Racing', style='Title.TLabel').grid(row=0, column=0, sticky='w')
    ttk.Label(outer, text='Name a run, check the connection, and start recording.', style='Subtitle.TLabel').grid(row=1, column=0, sticky='w', pady=(4, 18))

    fields = ttk.LabelFrame(outer, text='Session', padding=14)
    fields.grid(row=2, column=0, sticky='ew')
    fields.columnconfigure(0, weight=1)
    fields.columnconfigure(1, weight=1)
    location = tk.StringVar(value='shop')
    driver = tk.StringVar(value='no-driver')
    selected_port = tk.StringVar()
    baud = tk.StringVar(value='115200')
    preview = tk.StringVar()
    ttk.Label(fields, text='Location').grid(row=0, column=0, sticky='w')
    ttk.Label(fields, text='Driver').grid(row=0, column=1, sticky='w', padx=(16, 0))
    location_entry = ttk.Entry(fields, textvariable=location)
    location_entry.grid(row=1, column=0, sticky='ew', pady=(4, 12))
    driver_entry = ttk.Entry(fields, textvariable=driver)
    driver_entry.grid(row=1, column=1, sticky='ew', padx=(16, 0), pady=(4, 12))
    ttk.Label(fields, text='Receiver serial port').grid(row=2, column=0, sticky='w')
    ttk.Label(fields, text='Baud rate').grid(row=2, column=1, sticky='w', padx=(16, 0))
    ports = ttk.Combobox(fields, textvariable=selected_port, state='readonly')
    ports.grid(row=3, column=0, sticky='ew', pady=(4, 10))
    baud_box = ttk.Combobox(fields, textvariable=baud, state='readonly', values=['57600', '115200', '230400'])
    baud_box.grid(row=3, column=1, sticky='ew', padx=(16, 0), pady=(4, 10))
    ttk.Label(fields, text='Session name · Eastern time', style='Subtitle.TLabel').grid(row=4, column=0, columnspan=2, sticky='w')
    ttk.Label(fields, textvariable=preview, wraplength=720).grid(row=5, column=0, columnspan=2, sticky='w', pady=(4, 0))

    status_frame = ttk.Frame(outer)
    status_frame.grid(row=3, column=0, sticky='ew', pady=12)
    docker_status = tk.StringVar(value='Docker: not checked')
    port_status = tk.StringVar(value='Port: not checked')
    ttk.Label(status_frame, textvariable=docker_status).pack(side='left')
    ttk.Label(status_frame, textvariable=port_status).pack(side='left', padx=24)
    status = tk.StringVar(value='Ready when you are. Close Arduino Serial Monitor before starting.')
    status_label = ttk.Label(outer, textvariable=status, wraplength=750)
    status_label.grid(row=4, column=0, sticky='w', pady=(0, 10))

    buttons = ttk.Frame(outer)
    buttons.grid(row=5, column=0, sticky='ew', pady=(0, 12))
    start = ttk.Button(buttons, text='Start session', style='Start.TButton')
    start.pack(side='left')
    stop = ttk.Button(buttons, text='Stop & save', state='disabled')
    stop.pack(side='left', padx=(8, 18))
    check = ttk.Button(buttons, text='Check setup')
    check.pack(side='left')
    refresh = ttk.Button(buttons, text='Refresh ports')
    refresh.pack(side='left', padx=8)
    open_docker = ttk.Button(buttons, text='Open Docker')
    open_docker.pack(side='left')

    log_frame = ttk.LabelFrame(outer, text='Receiver activity', padding=8)
    log_frame.grid(row=6, column=0, sticky='nsew')
    counters = tk.StringVar(value='Received 0    Written 0    Invalid 0    Dropped 0')
    ttk.Label(log_frame, textvariable=counters).pack(anchor='w', pady=(0, 6))
    log = ScrolledText(log_frame, height=10, wrap='word', state='disabled', font=('Menlo', 10), bg='#111827', fg='#d1d5db', insertbackground='white')
    log.pack(fill='both', expand=True)
    recording = tk.StringVar(value='Local recording path will appear after capture starts.')
    ttk.Label(outer, textvariable=recording, wraplength=750, style='Subtitle.TLabel').grid(row=7, column=0, sticky='w', pady=(8, 6))
    links = ttk.Frame(outer)
    links.grid(row=8, column=0, sticky='ew')
    ttk.Button(links, text='Live dashboard', command=lambda: webbrowser.open('http://localhost:3000/d/osprey-can3')).pack(side='left')
    ttk.Button(links, text='Recorded runs', command=lambda: webbrowser.open('http://localhost:3000/d/osprey-recorded')).pack(side='left', padx=8)
    ttk.Label(links, text='Local recording + InfluxDB · Drive sync after stop', style='Subtitle.TLabel').pack(side='right')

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

    def inputs():
        try:
            value = int(baud.get())
        except ValueError:
            raise SetupError('Select a serial baud rate.') from None
        return port_devices.get(selected_port.get(), ''), value

    def begin():
        try:
            device, speed = inputs()
            session_name(location.get(), driver.get())
            controller.start(device, speed, location.get(), driver.get())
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
        ports.configure(state='disabled' if busy else 'readonly')
        baud_box.configure(state='disabled' if busy else 'readonly')
        stop.configure(state='normal' if busy and state != 'stopping' else 'disabled')
        stop.configure(text='Stop & save' if state in ('recording', 'stopping') else 'Cancel')

    def append_log(line):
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
        try:
            while True:
                kind, value = controller.events.get_nowait()
                if kind == 'state':
                    set_state(value)
                elif kind == 'status':
                    status.set(value)
                elif kind == 'error':
                    show_error(value)
                    append_log('ERROR: ' + value)
                elif kind == 'docker':
                    docker_status.set('Docker: ' + value.lower())
                elif kind == 'port':
                    port_status.set('Port: ' + value.lower())
                elif kind == 'session':
                    preview.set(value)
                elif kind == 'log':
                    append_log(value)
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
    window.protocol('WM_DELETE_WINDOW', close)
    refresh_ports()
    update_preview()
    window.after(100, poll)
    try:
        window.mainloop()
    finally:
        if controller.active:
            controller.stop()


if __name__ == '__main__':
    main()
