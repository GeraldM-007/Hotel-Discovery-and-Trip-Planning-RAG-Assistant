#Logging for the whole project while on deployment server: everything is written to rotating log files so errors can be found later for troubleshooting
#   app.log    - start-up sequence, pipeline stages, downloads, refresh runs
#   server.log - web server: requests and errors
import logging
import os
import sys
import time
from logging.handlers import RotatingFileHandler

from app.config import LOG_DIR, LOG_LEVEL

FORMAT = "%(asctime)s UTC | %(levelname)-8s | %(name)s | %(message)s"
SERVER_LOGGERS = ("uvicorn", "server")        #logger names that go to server.log
NOISY_LIBRARIES = ("httpx", "httpcore", "urllib3", "chromadb", "sentence_transformers",
                   "huggingface_hub", "filelock", "openai", "asyncio")
SECRET_VARIABLES = ("NVIDIA_API_KEY",)

_configured = False


class UtcFormatter(logging.Formatter):
    converter = time.gmtime

#never let an API key reach a log file
class RedactSecrets(logging.Filter):
    def filter(self, record):
        secrets = [os.getenv(name) for name in SECRET_VARIABLES if os.getenv(name)]
        if secrets:
            message = record.getMessage()
            for secret in secrets:
                message = message.replace(secret, "***")
            record.msg, record.args = message, ()
        return True


class OnlyLoggers(logging.Filter):
    def __init__(self, prefixes, include=True):
        super().__init__()
        self.prefixes, self.include = prefixes, include

    def filter(self, record):
        match = record.name.split(".")[0] in self.prefixes
        return match if self.include else not match


def _file_handler(filename, log_filter):
    handler = RotatingFileHandler(LOG_DIR / filename, maxBytes=10_000_000, backupCount=5, encoding="utf-8")
    handler.setFormatter(UtcFormatter(FORMAT))
    handler.addFilter(log_filter)
    return handler


def setup_logging():
    #safe to call many times (main.py, pipeline.py and server.py all call it)
    global _configured
    if _configured:
        return logging.getLogger()
    _configured = True

    root = logging.getLogger()
    root.setLevel(LOG_LEVEL)
    for handler in list(root.handlers):
        root.removeHandler(handler)

    #console (journald/systemd keeps this too)
    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(UtcFormatter(FORMAT))
    root.addHandler(console)

    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        root.addHandler(_file_handler("app.log", OnlyLoggers(SERVER_LOGGERS, include=False)))
        root.addHandler(_file_handler("server.log", OnlyLoggers(SERVER_LOGGERS, include=True)))
    except OSError as error:
        root.warning("Cannot write log files in %s (%s): logging to the console only", LOG_DIR, error)

    for handler in root.handlers:
        handler.addFilter(RedactSecrets())
    for name in NOISY_LIBRARIES:
        logging.getLogger(name).setLevel(logging.WARNING)
    return root
