"""Start the existing application with the published seed and bundled Python dependencies."""
import runpy, sys
from pathlib import Path
root=Path(__file__).resolve().parent
newsroom=root/'local-source/workspace/output/newsroom'
if '--included-only-confirmed' not in sys.argv:
    sys.path.insert(0,str(root/'offline-libs'))
    if '--keyword' not in sys.argv:sys.argv.append('--keyword')
sys.path.insert(0,str(newsroom))
runpy.run_path(str(newsroom/'app.py'),run_name='__main__')
