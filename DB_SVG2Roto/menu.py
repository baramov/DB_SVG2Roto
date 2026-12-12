import sys

sys.dont_write_bytecode = True

import nuke

# setup top menu
toolbar = nuke.menu("Nuke")
db_tools_menu = toolbar.addMenu("DB Tools")
db_svg2roto_menu = db_tools_menu.addMenu("DB SVG 2 Roto")

# add menu items
import db_svg2roto
db_svg2roto_menu.addCommand(
    'SVG 2 Roto', 'db_svg2roto.svg_to_roto()', shortcutContext=2)
