"""Entry point for PublisherPro.exe (PyInstaller)."""
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from client.main import main

    sys.exit(main())
