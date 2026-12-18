"""The spacing scale in CONTRIBUTING.md: margins, paddings and gaps only use its steps."""
import re
from pathlib import Path

CSS = Path(__file__).parents[2] / 'homebase' / 'static' / 'css'
SCALE = {0, 1, 2, 4, 6, 8, 12, 16, 20, 24, 32, 40, 48}
# Space for something of a known size, not rhythm: (file, value).
EXCEPTIONS = {
    ('base.css', 34),    # the search box's icon
    ('shell.css', 11),   # the chosen theme's card: 12 less its thicker border
    ('shell.css', 64),   # the phone's bottom bar
    ('home.css', 176), ('home.css', 112),   # the move buttons while arranging Home
}


def test_spacing_uses_the_scale():
    wrong = []
    for path in sorted(CSS.glob('*.css')):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            for value in re.findall(r'(?:gap|padding|margin)(?:-[a-z]+)*:\s*([^;}]+)', line):
                for size in re.findall(r'(?<![\w.])(\d+(?:\.\d+)?)px', value):
                    if float(size) not in SCALE and (path.name, float(size)) not in EXCEPTIONS:
                        wrong.append(f'{path.name}:{number}: {size}px')
    assert not wrong, 'Not on the spacing scale (see CONTRIBUTING.md, Spacing):\n' + '\n'.join(wrong)
