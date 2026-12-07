#!/usr/bin/env python3
"""Lance Chess-Analytic : python3 run.py [port]"""

import sys

from server.config import PORT
from server.httpd import serve

if __name__ == "__main__":
    serve(port=int(sys.argv[1]) if len(sys.argv) > 1 else PORT)
