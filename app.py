"""Starts Homebase; the code is in homebase/.

    python app.py                              run it without Docker
    flask --app app:create_app create-admin    and the other commands
"""

from homebase.app import create_app, main

__all__ = ["create_app", "main"]

if __name__ == "__main__":
    main()
