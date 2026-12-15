"""รัน server: python -m backend"""

import logging

from waitress import serve

from . import create_app

app = create_app()

if __name__ == "__main__":
    host, port = app.config["HOST"], app.config["PORT"]
    logging.getLogger("chillsip").info("ChillSip listening on http://%s:%s (lock=%s)",
                                       host, port, app.config["LOCK"])
    serve(app, host=host, port=port, threads=4)
