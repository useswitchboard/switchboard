"""python3 -m server [port]: the self-hosted server, one person's one bot (selfhosted/start.py). The hosted one is server/app.py."""
import sys

from server.selfhosted import folder

try: from server.selfhosted.start import main
except folder.Unusable as e: sys.exit(str(e))
main()
