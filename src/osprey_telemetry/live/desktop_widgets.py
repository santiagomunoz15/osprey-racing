"""Shared Tk styling and controls for the telemetry launcher."""
import sys
import tkinter as tk
from tkinter import font, ttk

from .pixel import bevel, lettering

BG = '#03070f'
PANEL = '#0a1626'
FIELD = '#030b15'
LINE = '#234567'
TEXT = '#e2f6ff'
MUTED = '#98b9d6'
BLUE = '#38baff'
CYAN = '#61e5ff'
AMBER = '#ffc56d'
RED = '#ff7889'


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
        self.scale = min(max(scale, 1), window.winfo_screenwidth() / 1000,
                         (window.winfo_screenheight() - 82) / 700)
        px = self.px
        self.pad = px(16)
        self.gap = px(14)
        self.edge = px(20)
        window.configure(bg=BG)
        window.geometry(f"{min(px(1120), window.winfo_screenwidth() - 40)}x"
                        f"{min(px(800), window.winfo_screenheight() - 82)}")
        window.minsize(px(960), px(694))

        fixed = font.nametofont('TkFixedFont', root=window).actual('family')
        if sys.platform == 'win32':
            fixed = 'Fixedsys' if self.scale == 1 and 'Fixedsys' in font.families(window) else 'Consolas'
        elif sys.platform == 'darwin':
            fixed = 'Menlo'
        self.body = (fixed, -px(15))
        self.bold = (fixed, -px(15), 'bold')
        self.images = {}
        self.window = window
        self.skins = []
        style = ttk.Style(window)
        style.theme_use('clam')
        style.configure('.', font=self.body, background=PANEL, foreground=TEXT,
                        bordercolor=LINE, darkcolor=LINE, lightcolor=LINE, focuscolor=BLUE)
        style.configure('TNotebook', background=BG, bordercolor=BG, lightcolor=BG, darkcolor=BG,
                        tabmargins=(self.edge, px(8), 0, 0))
        self._skin(style, 'Nav', ('#0c2036', '#254565', '#081528', '#051322'),
                   ('#0d3b65', '#3184bf', '#082647', '#2177b9'),
                   ('#084983', '#65dbff', '#0062a9', BLUE), selected='selected')
        style.layout('TNotebook.Tab', [('Nav.border', {'sticky': 'nsew', 'children': [
            ('Notebook.padding', {'sticky': 'nsew', 'children': [
                ('Notebook.focus', {'sticky': 'nsew', 'children': [('Notebook.label', {'sticky': 'nswe'})]})]})]})])
        style.configure('TNotebook.Tab', padding=(px(7), px(7)))
        style.map('TNotebook.Tab', padding=[], expand=[])
        self._skin(style, 'Key', ('#143858', '#3976a6', '#0c233b', '#020711'),
                   ('#105188', '#6aceff', '#003869', BLUE),
                   ('#0d365e', '#07213c', '#2275ad', BLUE))
        self._skin(style, 'Primary', ('#34baff', '#adf2ff', '#0072c9', '#001323'),
                   ('#7bdaff', '#e6fcff', '#009cee', BLUE),
                   ('#1498e2', '#0064b4', '#4dc7ff', CYAN))
        self._skin(style, 'Stop', (RED, '#ffc5ca', '#b82f4d', '#250710'),
                   ('#ff99a8', '#ffdeea', '#d03457', RED),
                   ('#e64f64', '#b8334a', '#ff9f9f', RED))
        for key, name in [('Key', 'TButton'), ('Primary', 'Primary.TButton'), ('Stop', 'Stop.TButton')]:
            style.layout(name, [(key + '.border', {'sticky': 'nsew', 'children': [
                ('Button.focus', {'sticky': 'nsew', 'children': [
                    ('Button.padding', {'sticky': 'nsew', 'children': [('Button.label', {'sticky': 'nswe'})]})]})]})])
            style.configure(name, anchor='center', width=0, focuscolor=TEXT,
                            padding=(px(9), px(6)) if key == 'Key' else (px(10), px(8)))
            style.map(name, background=[('disabled', PANEL), ('active', PANEL)])
        style.configure('Small.TButton', padding=(px(6), px(2)))
        style.configure('Link.TButton', padding=(px(5), px(5)))
        for name in ('TEntry', 'TCombobox'):
            style.configure(name, padding=px(7), fieldbackground=FIELD, insertcolor=TEXT,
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
                        borderwidth=0, font=self.body)
        style.map('Treeview', background=[('selected', '#1d507b')], foreground=[('selected', TEXT)])
        style.configure('Treeview.Heading', font=self.bold, background='#153657',
                        foreground=TEXT, padding=px(7), relief='flat')
        style.map('Treeview.Heading', background=[('active', LINE)])
        style.configure('Vertical.TScrollbar', background='#184d7a', troughcolor=FIELD,
                        borderwidth=0, arrowcolor=MUTED, arrowsize=px(13))
        style.map('Vertical.TScrollbar', background=[('active', BLUE)])

    def _skin(self, style, name, base, hover, selected_fill, selected='pressed'):
        images = [bevel(self.window, *colors) for colors in (
            base, hover, selected_fill, ('#101d2c', '#233751', '#09121f', '#06101e'))]
        self.skins.extend(images)
        style.element_create(name + '.border', 'image', images[0], ('disabled', images[3]),
                             (selected, images[2]), ('active', images[1]), border=6, padding=5)

    def image(self, text, color=TEXT, size='small'):
        key = (text, color, size)
        if key not in self.images:
            self.images[key] = lettering(self.window, text, color, size, self.px)
        return self.images[key]

    def pixel(self, parent, text, color=TEXT, size='small'):
        return self.label(parent, text, image=self.image(text, color, size))

    def readout(self, parent, variable, color=TEXT, warning=None):
        label = self.label(parent, variable)

        def redraw(*_):
            text = variable.get()
            if text != getattr(label, 'last_text', None):
                label.last_text = text
                ink = warning if warning and int(text) else color
                label.image = lettering(self.window, text, ink, 'score', self.px)
                label.configure(image=label.image)

        variable.trace_add('write', redraw)
        redraw()
        return label

    def button(self, parent, text, command, style='TButton'):
        button = ttk.Button(parent, command=command)
        self.button_face(button, text, style)
        return button

    def button_face(self, button, text, style, size='small'):
        ink = BG if style in ('Primary.TButton', 'Stop.TButton') else TEXT
        if style == 'Link.TButton':
            ink = CYAN
        button.configure(text=text, style=style,
                         image=(self.image(text, ink, size), 'disabled', self.image(text, '#627e98', size)))

    def px(self, value):
        return round(value * self.scale)

    def label(self, parent, text, *, color=TEXT, font=None, **options):
        key = 'textvariable' if isinstance(text, tk.Variable) else 'text'
        return tk.Label(parent, **{key: text}, bg=parent['bg'], fg=color, font=font or self.body,
                        anchor='w', justify='left', bd=0, padx=0, pady=0, **options)

    def panel(self, parent):
        box = tk.Frame(parent, bg=PANEL, highlightthickness=2, highlightbackground=LINE,
                       padx=self.pad, pady=self.px(14))
        # Keep edge details outside the content padding.
        tk.Frame(box, bg='#4078a6', height=2).place(x=0, y=0, relwidth=1, bordermode='outside')
        tk.Frame(box, bg=BLUE, height=2, width=self.px(40)).place(x=0, y=0, bordermode='outside')
        return box

    def table(self, parent, columns):
        frame = tk.Frame(parent, bg=FIELD, highlightthickness=2, highlightbackground=LINE)
        frame.pack(fill='both', expand=True)
        table = ttk.Treeview(frame, columns=[key for key, _, _ in columns], show='headings', height=1)
        for key, title, width in columns:
            anchor = 'w' if key in ('id', 'channel', 'state', 'file', 'folder') else 'e'
            table.heading(key, text=title.upper(), anchor=anchor)
            table.column(key, width=self.px(width), anchor=anchor, minwidth=self.px(45),
                         stretch=key in ('channel', 'file'))
        scrollbar = ttk.Scrollbar(frame, command=table.yview)
        table.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        table.pack(fill='both', expand=True)
        for tag, color in [('Receiving', CYAN), ('Stale', AMBER), ('No data', RED), ('Stopped', MUTED)]:
            table.tag_configure(tag, foreground=color)
        return table


class Log(tk.Frame):
    """Selectable, bounded output. Preserve scroll position while reading history."""
    def __init__(self, parent, theme, title, hint):
        super().__init__(parent, bg=FIELD, highlightthickness=2, highlightbackground=LINE)
        bar = tk.Frame(self, bg=PANEL, padx=theme.pad, pady=theme.px(6))
        bar.pack(fill='x')
        theme.pixel(bar, '>_', BLUE, 'title').pack(side='left', padx=(0, theme.px(10)))
        theme.pixel(bar, title).pack(side='left')
        theme.button(bar, 'Clear', self.clear, 'Small.TButton').pack(side='right')
        self.path = tk.StringVar(self)
        theme.label(bar, self.path, color=MUTED, width=1).pack(side='right', fill='x', expand=True,
                                                          padx=theme.gap)
        self.output = tk.Text(self, font=theme.body, bg=FIELD, fg=TEXT, wrap='word', height=1, width=1,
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
