"""Builds the Moth Priest theme for MO2 by recolouring VS15 Dark 2.5.0 (GPL-3.0; chintsu_kun, holt59 and the MO2 Team).

    python tools/build_theme.py "<MO2>/stylesheets/vs15 Dark.qss" "<MO2>/stylesheets/vs15" mo2_mcp/theme

Writes "Moth Priest.qss" and the "Moth Priest" image folder. Needs Pillow (pip install pillow); the plugin itself
does not. The palette is the Moth Priest plugin's own: the Nexus page's slate green, the moth icon's parchment,
gold lettering."""
import re, sys, os
from PIL import Image

SRC_QSS, SRC_IMG, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
NAME = "Moth Priest"
MAP = {  # the Moth Priest plugin's look: the Nexus page's slate green, the icon's parchment, gold lettering
 "2d2d30":"213237","252526":"1b2a2f","1e1e1e":"182429","262626":"1d2c31","1b1b1c":"172327","1a1a1c":"162226",
 "222222":"1a282d","333337":"2a3d43","333334":"293c42","3f3f46":"3a5058","3e3e42":"385058","3e3e40":"374e55",
 "424245":"3f565e","46464a":"445c63","4d4d50":"4b636a","555558":"546b70","656565":"7d8a84","686868":"82908a",
 "707070":"5c7a72","9e9e9e":"a89a7c","b9b9ba":"c2b190","bcbcbc":"bfae88","dcdcdc":"e3d6b6","dddddd":"2f4a50",
 "e6e6e6":"e3d6b6","efebef":"efe5d0","f1f1f1":"ebddca","f6f6f6":"f3ead8","3399ff":"3f6b66","007acc":"d4b97a",
 "1c97ea":"d4b97a","bee6fd":"3f6b66","3c7fb1":"d4b97a","06b025":"5b8a70","661111":"6a2020","000000":"ebddca",
}
qss = open(SRC_QSS, encoding="utf-8").read()
qss = qss.split("*/", 1)[1]   # drop vs15's header; ours below credits it
def col(m):
    h = m.group(1).lower()
    if len(h) == 3:
        h3 = {"f00": "d04040", "000": "2a1c18"}.get(h)
        if h3 is None: raise SystemExit(f"unmapped #{h}")
        return "#" + h3
    if h not in MAP: raise SystemExit(f"unmapped #{h}")
    return "#" + MAP[h]
qss = re.sub(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b", col, qss)
qss = qss.replace("rgba(51, 153, 255, 0.3)", "rgba(212, 185, 122, 0.16)")
qss = qss.replace("url(./vs15/", f"url(./{NAME}/")
assert "rgba(51" not in qss and "vs15/" not in qss
header = f"""/*!*************************************
  {NAME}
****************************************
  The Moth Priest look for Mod Organizer 2: the slate green of the Moth Priest page, parchment text from the moth icon, gold accents.
  Author: SilentSilo45 (Wasarion on GitHub), with Claude
  Based on: VS15 Dark 2.5.0 by chintsu_kun, holt59 and the MO2 Team
            (https://github.com/nikolay-borzov/modorganizer-themes), recoloured.
  Licence: GNU General Public License v3.0 (https://www.gnu.org/licenses/gpl-3.0.en.html)
****************************************
*/"""
extra = """

/* Moth Priest touches: serif headings, a gold line under the selected tab */
QHeaderView::section,
QTabBar::tab,
QGroupBox::title {
  font-family: "Georgia", "Times New Roman", serif;
}

QTabBar::tab:hover {
  background-color: #2f4a50;
}

QTabBar::tab:selected,
QTabBar::tab:selected:hover {
  color: #ebddca;
  background-color: #3f6b66;
  border-bottom: 2px solid #d4b97a;
}

/* gold buttons get dark ink text, so the words stay readable */
QPushButton:hover,
QPushButton:checked,
QPushButton:focus,
QPushButton:pressed,
QPushButton:checked:hover {
  color: #2a1c18;
}

/* dialog buttons and the plugin list's buttons (Sort ...) are slate green with parchment text */
QDialog QPushButton:hover,
QDialog QPushButton:focus,
QDialog QPushButton:checked,
QDialog QPushButton:pressed,
QWidget#tabESPs QToolButton:hover,
QWidget#tabESPs QToolButton:focus {
  color: #ebddca;
}

QToolTip {
  color: #2a1c18;
  background-color: #ebddca;
  border: 1px solid #d4b97a;
}
"""
os.makedirs(os.path.join(OUT, NAME), exist_ok=True)
open(os.path.join(OUT, NAME + ".qss"), "w", encoding="utf-8", newline="\n").write(header + qss.rstrip() + "\n" + extra)

def lerp(a, b, t): return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))
DARK, LIGHT = (0x2a, 0x3d, 0x43), (0xeb, 0xd9, 0xa8)
for fn in sorted(os.listdir(SRC_IMG)):
    if not fn.endswith(".png"): continue
    im = Image.open(os.path.join(SRC_IMG, fn)).convert("RGBA")
    px = im.load()
    for y in range(im.height):
        for x in range(im.width):
            r, g, b, a = px[x, y]
            if a == 0: continue
            L = (0.299 * r + 0.587 * g + 0.114 * b) / 255
            if "hover" in fn and "sub-menu" in fn: L = max(L, 0.85)   # was blue: make it bright gold
            px[x, y] = lerp(DARK, LIGHT, L) + (a,)
    im.save(os.path.join(OUT, NAME, fn))
print("ok", len(os.listdir(os.path.join(OUT, NAME))), "images")
