"""`python -m openeve` (or the OpenEVE program) starts the HUD. Other uses, for looking into a problem:

  openeve recorder                 record without the panels, until Ctrl-C
  openeve windows                  list the EVE client windows this system shows
  openeve ocr PICTURE              print the text read from a picture file, row by row
  openeve shot [CHARACTER] FILE    save the picture taken of a client's window
  openeve read SYSTEM [CHARACTER]  one read of the customs offices, as on entering a system"""
import json
import sys

from . import __version__


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    cmd = a[0] if a else ""
    if cmd in ("-h", "--help", "help"):
        print(__doc__)
    elif cmd in ("-V", "--version"):
        print(__version__)
    elif cmd == "recorder":
        from . import recorder
        recorder.main()
    elif cmd == "windows":
        from . import platform as plat
        for w in plat.eve_windows():
            print(json.dumps(w))
    elif cmd == "ocr" and len(a) == 2:
        from PIL import Image
        from . import platform as plat
        for text, box in plat.read_lines(Image.open(a[1]).convert("RGB")):
            print(f"{box[0]:.3f},{box[1]:.3f}  {text!r}")
    elif cmd == "shot" and len(a) in (2, 3):
        from . import platform as plat
        win, why = plat.pick_window(a[1] if len(a) == 3 else None)
        img, how = plat.grab_window(win) if win else (None, why)
        if img is None:
            sys.exit(f"no picture: {how}")
        img.save(a[-1])
        print(f"{how}: {img.width}x{img.height} -> {a[-1]}")
    elif cmd == "read" and len(a) in (2, 3):
        from .reader import once
        print(json.dumps(once.read_once(a[1], a[2] if len(a) == 3 else None), indent=2))
    elif not cmd:
        from . import app
        return app.main(sys.argv)
    else:
        sys.exit(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
