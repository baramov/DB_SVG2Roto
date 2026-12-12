import os
import sys
import nuke
import nukescripts
import db_svg2roto

sys.dont_write_bytecode = True

# setup top menu
toolbar = nuke.menu("Nuke")
db_tools_menu = toolbar.addMenu("DB Tools")
db_backdrop_menu = db_tools_menu.addMenu("DB SVG 2 Roto")

# add menu items
db_backdrop_menu.addCommand(
    'SVG 2 Roto', 'db_svg2roto.function()', "alt+b", shortcutContext=2)
