"""python3 -m server: the self-hosted server, one person's one bot (selfhosted/start.py). The hosted one is server/app.py.
python3 -m server setup: what to do before the first start (selfhosted/setup.py)."""
import sys

from server.selfhosted import folder

try:
    if sys.argv[1:2] == ["setup"]:
        from server.selfhosted.setup import main
        main(sys.argv[2:])
    elif sys.argv[1:]: raise folder.Unusable("usage: python3 -m server [setup]\nFor another port than 8765, set PORT for both: PORT=9000 python3 -m server")
    else:
        from server.selfhosted.start import main
        main()
except folder.Unusable as e: sys.exit(str(e))
