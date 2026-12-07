"""Raise the Cubism WebGL mask limit for high-mask models such as deepfish.

The bundled frontend initializes LAppModel with one mask render texture, which
supports at most 36 clipping masks. deepfish has 49; the overflow makes facial
parts draw on top of each other. Re-run this after replacing the built frontend.
"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "digital-human/frontend/assets/main-nu7uwxNJ.js"
OLD = "createRenderer(o=1){"
NEW = "createRenderer(o=2){"


def main() -> None:
    source = BUNDLE.read_text(encoding="utf-8")
    if NEW in source:
        print(f"{BUNDLE} already patched")
        return
    if source.count(OLD) != 1:
        raise SystemExit(f"expected exactly one {OLD!r} in {BUNDLE}")
    BUNDLE.write_text(source.replace(OLD, NEW, 1), encoding="utf-8")
    print(f"patched {BUNDLE}")


if __name__ == "__main__":
    main()
