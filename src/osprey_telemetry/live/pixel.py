"""Small bitmap display face and resizable pixel borders for the Tk launcher."""
import tkinter as tk

# Each row is a five-bit mask. Only fixed labels and numeric readouts use this
# face. Arbitrary text (including filenames and serial output) stays native.
GLYPHS = {
    'A': (14, 17, 17, 31, 17, 17, 17), 'B': (30, 17, 17, 30, 17, 17, 30),
    'C': (15, 16, 16, 16, 16, 16, 15), 'D': (30, 17, 17, 17, 17, 17, 30),
    'E': (31, 16, 16, 30, 16, 16, 31), 'F': (31, 16, 16, 30, 16, 16, 16),
    'G': (15, 16, 16, 23, 17, 17, 15), 'H': (17, 17, 17, 31, 17, 17, 17),
    'I': (31, 4, 4, 4, 4, 4, 31),      'J': (7, 2, 2, 2, 2, 18, 12),
    'K': (17, 18, 20, 24, 20, 18, 17), 'L': (16, 16, 16, 16, 16, 16, 31),
    'M': (17, 27, 21, 21, 17, 17, 17), 'N': (17, 25, 21, 21, 19, 17, 17),
    'O': (14, 17, 17, 17, 17, 17, 14), 'P': (30, 17, 17, 30, 16, 16, 16),
    'Q': (14, 17, 17, 17, 21, 18, 13), 'R': (30, 17, 17, 30, 20, 18, 17),
    'S': (15, 16, 16, 14, 1, 1, 30),   'T': (31, 4, 4, 4, 4, 4, 4),
    'U': (17, 17, 17, 17, 17, 17, 14), 'V': (17, 17, 17, 17, 17, 10, 4),
    'W': (17, 17, 17, 21, 21, 27, 17), 'X': (17, 17, 10, 4, 10, 17, 17),
    'Y': (17, 17, 10, 4, 4, 4, 4),     'Z': (31, 1, 2, 4, 8, 16, 31),
    '0': (14, 17, 19, 21, 25, 17, 14), '1': (4, 12, 4, 4, 4, 4, 14),
    '2': (30, 1, 1, 14, 16, 16, 31),    '3': (30, 1, 1, 14, 1, 1, 30),
    '4': (17, 17, 17, 31, 1, 1, 1),    '5': (31, 16, 16, 30, 1, 1, 30),
    '6': (14, 16, 16, 30, 17, 17, 14), '7': (31, 1, 2, 4, 8, 8, 8),
    '8': (14, 17, 17, 14, 17, 17, 14), '9': (14, 17, 17, 15, 1, 1, 14),
    ':': (0, 4, 4, 0, 4, 4, 0),        '/': (1, 1, 2, 4, 8, 16, 16),
    '▶': (16, 24, 28, 30, 28, 24, 16), '■': (0, 31, 31, 31, 31, 31, 0),
    '…': (0, 0, 0, 0, 0, 0, 21),       '&': (12, 18, 20, 8, 21, 18, 13),
    '+': (0, 4, 4, 31, 4, 4, 0),       '↗': (0, 31, 3, 5, 9, 17, 0),
    '>': (16, 8, 4, 2, 4, 8, 16),      '_': (0, 0, 0, 0, 0, 0, 31),
    '●': (0, 14, 31, 31, 31, 14, 0),   '-': (0, 0, 0, 31, 0, 0, 0),
    '↓': (4, 4, 4, 21, 14, 4, 0),      '×': (0, 17, 10, 4, 10, 17, 0),
    '!': (4, 4, 4, 4, 4, 0, 4),        '▣': (31, 17, 31, 31, 17, 17, 31),
}

# Grid lines for each display size, snapped to whole screen pixels.
FACES = {
    'small': ((0, 2, 3, 4, 5, 7), (0, 2, 3, 4, 6, 7, 8, 10), 2),
    'title': ((0, 2, 4, 6, 8, 10), (0, 2, 4, 6, 8, 10, 12, 14), 2),
    'score': ((0, 3, 5, 8, 10, 13), (0, 3, 6, 9, 12, 15, 18, 21), 3),
}


def lettering(master, text, color, size, scale):
    """Draw a transparent caption. Replacing the image releases its old pixels."""
    xs, ys, spacing = FACES[size]
    x = 0
    glyphs = []
    for char in text.upper():
        if char == ' ':
            x += xs[-1] // 2 + spacing
            continue
        if char == ':':
            x -= xs[1]
        glyphs.append((x, GLYPHS[char]))
        x += xs[-1] + spacing
        if char == ':':
            x -= xs[1]
    width = scale(glyphs[-1][0]) + scale(xs[-1]) if glyphs else 1
    image = tk.PhotoImage(master=master, width=width, height=scale(ys[-1]))
    # Snap the same letter identically everywhere, even at fractional DPI.
    lefts = [scale(value) for value in xs]
    tops = [scale(value) for value in ys]
    for start, rows in glyphs:
        origin = scale(start)
        for y, mask in enumerate(rows):
            for col in range(5):
                if mask & (16 >> col):
                    image.put(color, to=(origin + lefts[col], tops[y],
                                         origin + lefts[col + 1], tops[y + 1]))
    return image


def bevel(master, fill, light, dark, edge):
    """Nine-slice button skin with square highlights and stepped corners."""
    image = tk.PhotoImage(master=master, width=16, height=16)
    for inset, color in ((0, edge), (2, light), (4, fill)):
        image.put(color, to=(inset + 2, inset, 14 - inset, 16 - inset))
        image.put(color, to=(inset, inset + 2, 16 - inset, 14 - inset))
    image.put(dark, to=(4, 11, 12, 14))
    image.put(dark, to=(12, 4, 14, 12))
    return image


# Each icon uses the same three tones for the highlights, body and shadow.
ICONS = {
    'port': (
        '...wwwwww...', '...wbbbbw...', '...wbwbww...', '...wbbbbw...',
        '..wwwwwwww..', '..bbbbbbbs..', '..bbbbbbbs..', '..sbbbbbbs..',
        '...ssssss...', '....sbb.....', '.....bb.....', '.....bs.....',
    ),
    'docker': (
        '............', '.....ww.....', '.....bb.....', '...ww.ww....',
        '...bb.bb...w', '.ww.ww.ww.bb', '.bb.bb.bb.bs', 'wwwwwwwwwws.',
        'sbbbbbbbbbs.', '.sbwwbbbss..', '..ssssss....', '............',
    ),
    'services': (
        '............', '.........ww.', '.........wb.', '.....ww..wb.',
        '.....wb..wb.', '.....wb..bb.', '.ww..bb..bb.', '.wb..bb..bb.',
        '.bb..bb..bs.', '.bs..bs..bs.', '............', 'ssssssssssss',
    ),
}


def status_icon(master, key, scale):
    image = tk.PhotoImage(master=master, width=12, height=12)
    palette = {'w': '#b6e9ff', 'b': '#249aff', 's': '#115aa6'}
    for y, row in enumerate(ICONS[key]):
        for x, cell in enumerate(row):
            if cell != '.':
                image.put(palette[cell], to=(x, y))
    return image.zoom(scale)
