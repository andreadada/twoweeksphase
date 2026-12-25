"""Entry point for optional self-contained desktop development candidates."""
import sys
from twp_companion import desktop


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        from twp_companion.bridge import ASSETS
        assert (ASSETS / "index.html").is_file()
        import tkinter
        from twp_companion import workspace, paper_desktop
        print("Companion packaged modules and assets available.")
    else:
        sys.exit(desktop.main())
