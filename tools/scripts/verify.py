"""Run selected offline checks, or prepare synthetic cards for the optional web check."""
import argparse
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'tools'), str(ROOT)]
import mymod
from PIL import Image, ImageDraw


def test_cards():
    folder = ROOT / 'src/local' / 'test_cards'
    folder.mkdir(parents=True, exist_ok=True)
    specs = [('01_demo_a_studio.png', '#e94e50', 'A / STUDIO', 'CANDIDATE 01'),
             ('02_demo_a_match.png', '#267ca7', 'A / MATCH', 'CANDIDATE 02'),
             ('03_demo_b_studio.png', '#d4a12f', 'B / STUDIO', 'CANDIDATE 03')]
    for name, color, title, subtitle in specs:
        path = folder / name
        if path.exists():
            continue
        image = Image.new('RGB', (640, 800), '#111e2b')
        draw = ImageDraw.Draw(image)
        draw.rectangle((24, 24, 616, 776), outline=color, width=12)
        draw.ellipse((180, 130, 460, 410), fill=color)
        draw.rounded_rectangle((90, 420, 550, 650), radius=90, fill=color)
        draw.text((60, 55), 'TEST ONLY / NOT A PLAYER', fill='white', font_size=30)
        draw.text((190, 320), title, fill='#101c29', font_size=36)
        draw.text((135, 690), subtitle, fill='white', font_size=36)
        image.save(path)
    print(f'Test cards (not generated portraits): {folder}', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pattern', nargs='?', default='test_*.py', help='测试文件匹配模式')
    parser.add_argument('--cards-only', action='store_true', help='只准备网页检查色卡，不运行测试')
    args = parser.parse_args()
    if args.cards_only:
        test_cards()
        raise SystemExit(0)
    suite = unittest.defaultTestLoader.discover(str(ROOT / 'tests'), pattern=args.pattern)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
