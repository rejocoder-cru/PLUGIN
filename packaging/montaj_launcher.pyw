"""Entry point for the Windows build (PyInstaller)."""
import sys

from montaj.gui.app import main

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--cli":
        from montaj.cli import main as cli_main
        sys.exit(cli_main(sys.argv[2:]))
    sys.exit(main())
