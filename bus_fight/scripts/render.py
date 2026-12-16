"""Render the animation frames (resumable: frames already on disk are skipped)."""
import bpy, os, sys
proj = os.path.abspath(sys.argv[-1])
bpy.ops.wm.open_mainfile(filepath=os.path.join(proj, "bus_fight.blend"))
r = bpy.context.scene.render
r.filepath = os.path.join(proj, "render", "frames", "f_")
r.use_overwrite = False; r.use_placeholder = True
bpy.ops.render.render(animation=True)
