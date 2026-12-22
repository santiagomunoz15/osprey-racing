"""Shared Tk styling and controls for the telemetry launcher."""
import sys
import tkinter as tk
from tkinter import font, ttk

BG = '#0b1018'
PANEL = '#141d29'
FIELD = '#0d1520'
LINE = '#293648'
TEXT = '#eef4fc'
MUTED = '#a1b1c6'
BLUE = '#4bb6ff'
GREEN = '#47dca6'
AMBER = '#ffca71'
RED = '#ff858b'


def brand(window, path, width):
    """Display the wordmark and use its left-hand bird at native icon sizes."""
    try:
        logo = tk.PhotoImage(master=window, file=path)
    except tk.TclError:
        return None
    try:
        bird = tk.PhotoImage(master=window, width=448, height=448)
        # Clip the wordmark and checker stripe away from the bird's beak and feet.
        for top, bottom, right in ((0, 190, 408), (190, 294, 384), (294, 325, 395),
                                   (325, 341, 400), (341, 367, 406), (367, 428, 389),
                                   (428, 448, 260)):
            window.tk.call(bird, 'copy', logo, '-from', 0, top, right, bottom, '-to', 20, top)
        icons = [bird.subsample(n) for n in (2, 7, 14, 28)]
        window.iconphoto(True, *icons)
        if sys.platform == 'win32':
            window.iconphoto(False, *icons)  # Also set the HWND's own small and large icons.
    except tk.TclError:
        pass  # Some window managers only support the system icon.
    return logo.subsample(max(1, round(logo.width() / width)))


class Theme:
    def __init__(self, window):
        # Keep controls usable on high-DPI displays and smaller trackside laptops.
        scale = window.winfo_fpixels('1i') / 96 if sys.platform != 'darwin' else 1
        self.scale = min(max(scale, 1), window.winfo_screenwidth() / 980,
                         (window.winfo_screenheight() - 82) / 690)
        px = self.px
        self.pad = px(18)
        self.gap = px(16)
        self.edge = px(24)
        window.configure(bg=BG)
        window.geometry(f"{min(px(1080), window.winfo_screenwidth() - 40)}x"
                        f"{min(px(780), window.winfo_screenheight() - 82)}")
        window.minsize(px(930), px(685))

        family = font.nametofont('TkDefaultFont', root=window).actual('family')
        fixed = font.nametofont('TkFixedFont', root=window).actual('family')
        if sys.platform == 'win32':
            family, fixed = 'Segoe UI', 'Consolas'
        elif sys.platform == 'darwin':
            family, fixed = 'Helvetica Neue', 'Menlo'
        self.body = (family, -px(14))
        self.bold = (family, -px(14), 'bold')
        self.caption = (family, -px(12), 'bold')
        self.title = (family, -px(18), 'bold')
        self.metric = (family, -px(26), 'bold')
        self.mono = (fixed, -px(14))
        self.timer = (fixed, -px(20), 'bold')
        style = ttk.Style(window)
        style.theme_use('clam')
        style.configure('.', font=self.body, background=PANEL, foreground=TEXT,
                        bordercolor=LINE, darkcolor=LINE, lightcolor=LINE, focuscolor=BLUE)
        style.configure('TNotebook', background=BG, bordercolor=BG, lightcolor=BG, darkcolor=BG,
                        tabmargins=(self.edge, 0, 0, 0))
        # A scalable bottom rule keeps the current page visible without a raised tab.
        self.tab = tk.PhotoImage(master=window, width=4, height=4)
        self.tab.put(BG, to=(0, 0, 4, 4))
        self.active_tab = self.tab.copy()
        self.active_tab.put(BLUE, to=(0, 1, 4, 4))
        style.element_create('Nav.tab', 'image', self.tab, ('selected', self.active_tab), border=(0, 0, 0, 3))
        style.layout('TNotebook.Tab', [('Nav.tab', {'sticky': 'nsew', 'children': [
            ('Notebook.padding', {'sticky': 'nsew', 'children': [
                ('Notebook.focus', {'sticky': 'nsew', 'children': [('Notebook.label', {'sticky': 'nswe'})]})]})]})])
        tab_padding = (px(11), px(10))
        style.configure('TNotebook.Tab', font=self.bold, padding=tab_padding, foreground=MUTED)
        style.map('TNotebook.Tab', foreground=[('selected', BLUE), ('active', TEXT)],
                  padding=[('selected', tab_padding)],
                  expand=[('selected', (0, 0, 0, 0))])

        for name, base, hover, ink in (
                ('TButton', '#233145', '#32455e', TEXT),
                ('Primary.TButton', '#29aaff', '#65c5ff', '#031521'),
                ('Stop.TButton', RED, '#ffa5a8', '#290910'),
                ('Link.TButton', BG, PANEL, BLUE),
                ('Small.TButton', PANEL, '#233145', MUTED)):
            style.configure(name, font=self.bold, background=base, foreground=ink,
                            relief='flat', borderwidth=0, anchor='center', width=0,
                            padding=(px(12), px(8)), focuscolor=ink)
            style.map(name, background=[('disabled', PANEL), ('pressed', '#426181'), ('active', hover)],
                      foreground=[('disabled', '#74859c'), ('pressed', TEXT)],
                      bordercolor=[('focus', BLUE)])
        style.configure('Small.TButton', padding=(px(8), px(3)), font=self.body)
        style.configure('Link.TButton', padding=(px(8), px(6)))
        for name in ('TEntry', 'TCombobox'):
            style.configure(name, padding=px(8), fieldbackground=FIELD, insertcolor=TEXT,
                            arrowcolor=TEXT, arrowsize=px(15), selectbackground='#255a88',
                            selectforeground=TEXT)
            style.map(name, fieldbackground=[('disabled', PANEL), ('readonly', FIELD)],
                      foreground=[('disabled', MUTED), ('readonly', TEXT)],
                      bordercolor=[('focus', BLUE), ('active', MUTED)],
                      lightcolor=[('focus', BLUE)], darkcolor=[('focus', BLUE)],
                      background=[('active', LINE), ('readonly', FIELD)],
                      arrowcolor=[('disabled', MUTED), ('active', BLUE)])
        for key, value in dict(background=FIELD, foreground=TEXT, selectBackground='#255a88',
                               selectForeground=TEXT, font=self.body).items():
            window.option_add('*TCombobox*Listbox.' + key, value)
        style.configure('Treeview', rowheight=px(30), background=FIELD, fieldbackground=FIELD,
                        borderwidth=0, font=self.mono)
        style.map('Treeview', background=[('selected', '#1d507b')], foreground=[('selected', TEXT)])
        style.configure('Treeview.Heading', font=self.bold, background='#202d3e',
                        foreground=TEXT, padding=px(7), relief='flat')
        style.map('Treeview.Heading', background=[('active', LINE)])
        style.configure('Vertical.TScrollbar', background='#35465c', troughcolor=FIELD,
                        borderwidth=0, arrowcolor=MUTED, arrowsize=px(13))
        style.map('Vertical.TScrollbar', background=[('active', '#506682')])

    def px(self, value):
        return round(value * self.scale)

    def label(self, parent, text, *, color=TEXT, font=None, **options):
        key = 'textvariable' if isinstance(text, tk.Variable) else 'text'
        return tk.Label(parent, **{key: text}, bg=parent['bg'], fg=color, font=font or self.body,
                        anchor='w', justify='left', bd=0, padx=0, pady=0, **options)

    def panel(self, parent):
        return tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground=LINE,
                        padx=self.pad, pady=self.px(14))

    def table(self, parent, columns):
        frame = tk.Frame(parent, bg=FIELD, highlightthickness=1, highlightbackground=LINE)
        frame.pack(fill='both', expand=True)
        table = ttk.Treeview(frame, columns=[key for key, _, _ in columns], show='headings', height=1)
        for key, title, width in columns:
            anchor = 'w' if key in ('id', 'channel', 'state') else 'e'
            table.heading(key, text=title, anchor=anchor)
            table.column(key, width=self.px(width), anchor=anchor, minwidth=self.px(45),
                         stretch=key == 'channel')
        scrollbar = ttk.Scrollbar(frame, command=table.yview)
        table.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        table.pack(fill='both', expand=True)
        for tag, color in [('Receiving', GREEN), ('Stale', AMBER), ('No data', RED), ('Stopped', MUTED)]:
            table.tag_configure(tag, foreground=color)
        return table


class Log(tk.Frame):
    """Selectable, bounded output. Preserve scroll position while reading history."""
    def __init__(self, parent, theme, title, hint):
        super().__init__(parent, bg=FIELD, highlightthickness=1, highlightbackground=LINE)
        bar = tk.Frame(self, bg=PANEL, padx=theme.pad, pady=theme.px(6))
        bar.pack(fill='x')
        theme.label(bar, '>_', font=theme.mono, color=BLUE).pack(side='left', padx=(0, theme.px(10)))
        theme.label(bar, title, font=theme.bold).pack(side='left')
        ttk.Button(bar, text='Clear', style='Small.TButton', command=self.clear).pack(side='right')
        self.path = tk.StringVar(self)
        theme.label(bar, self.path, color=MUTED, width=1).pack(side='right', fill='x', expand=True,
                                                          padx=theme.gap)
        self.output = tk.Text(self, font=theme.mono, bg=FIELD, fg=TEXT, wrap='word', height=1, width=1,
                              relief='flat', highlightthickness=0, padx=theme.pad, pady=theme.px(10),
                              selectbackground='#255a88', selectforeground=TEXT, spacing1=2)
        scrollbar = ttk.Scrollbar(self, command=self.output.yview)
        self.output.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        self.output.pack(fill='both', expand=True)
        self.output.tag_configure('hint', foreground=MUTED)
        self.output.tag_configure('warning', foreground=AMBER)
        self.output.tag_configure('error', foreground=RED)
        self.hint = hint
        self.clear()

    def clear(self):
        self.output.configure(state='normal')
        self.output.delete('1.0', 'end')
        self.output.insert('end', self.hint, 'hint')
        self.output.configure(state='disabled')

    def append(self, line):
        follow = self.output.yview()[1] >= 0.999
        self.output.configure(state='normal')
        if self.output.tag_ranges('hint'):
            self.output.delete('1.0', 'end')
            follow = True
        tag = 'error' if 'ERROR' in line else 'warning' if 'WARNING' in line else ''
        self.output.insert('end', line + '\n', tag)
        if int(self.output.index('end-1c').split('.')[0]) > 500:
            self.output.delete('1.0', '100.0')
        if follow:
            self.output.see('end')
        self.output.configure(state='disabled')
