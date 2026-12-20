# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTIBILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
# General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <http://www.gnu.org/licenses/>.

bl_info = {
    "name": "STORM Rig Generator",
    "author": "ByAnon",
    "description": "",
    "blender": (4, 2, 0),
    "version": (2, 1, 0),
    "location": "",
    "warning": "",
    "category": "Generic",
}

from . import rig_adapt as rig_adapt, Panels, rigify_operators as rigify_operators, rig_adapt_spine, face


def register():
    rig_adapt.register()
    Panels.register()
    rigify_operators.register()
    rig_adapt_spine.register()
    face.register()

def unregister():
    rig_adapt.unregister()
    Panels.unregister()
    rigify_operators.unregister()
    rig_adapt_spine.unregister()
    face.unregister()
