"""Entry point for publisher-pro-server.exe (PyInstaller)."""
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from server.main import main

    sys.exit(main())
