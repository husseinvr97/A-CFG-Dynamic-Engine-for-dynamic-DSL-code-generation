from app import *
from app.etl.controllers import *
from app.gui.ui_compiler import UICompiler
from app.core.logging_config import configure_logging


if __name__ == "__main__":
    configure_logging()
    app = UICompiler()
    app.mainloop()
