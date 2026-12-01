"""Starts Shorts Studio.

Normal use:   start the server, then open it in its own app window.
Fallback:     `python -m app.main --browser` opens it in your web browser instead.
Closing the window (or pressing Ctrl+C in browser mode) stops everything.
"""

import functools
import sys
import time
import webbrowser

from app.server import APP_NAME, BackgroundServer, recorder

print = functools.partial(print, flush=True)  # show messages immediately, even in a log file


def main() -> None:
    server = BackgroundServer()
    server.start()
    print(f"{APP_NAME} is running at {server.url}")

    try:
        if "--browser" in sys.argv:
            webbrowser.open(server.url)
            print("Opened in your browser. Press Ctrl+C here to quit.")
            while True:
                time.sleep(1)
        else:
            import webview  # pywebview: shows our pages in a native Mac window

            webview.create_window(APP_NAME, server.url, width=1100, height=800, min_size=(800, 600))
            webview.start()  # waits here until the window is closed
    except KeyboardInterrupt:
        pass
    finally:
        recorder.close()  # let go of the microphone
        server.stop()
        print(f"{APP_NAME} stopped.")


if __name__ == "__main__":
    main()
