"""BUS vs STICKMAN - procedural Blender (bpy) scene builder.

Builds every model, material, light, orthographic / isometric camera and all
animation, then saves bus_fight.blend. Run with the `bpy` Python module:

    python build_scene.py <project_dir>

Timeline (24 fps, 456 frames = 19 s)
  A   1- 72  isometric     bus drives in across the desk
  B  73-168  ortho front   bus "clones" a minibus out of voxels (MoGraph-style
                           cloner + step effector, done procedurally)
  C 169-216  isometric     stickman drops from the sky, superhero landing
  D 217-300  ortho front   minibus charges, stickman flips over it and kicks it
  E 301-380  iso / ortho   bus charges, stickman punches it into the monitor
  F 381-456  isometric     pull-back, victory pose
"""
import bpy, bmesh, math, json, os, random, sys
from math import radians, sin, cos, pi
from mathutils import Vector, Euler
from bpy_extras.object_utils import world_to_camera_view

PROJ = os.path.abspath(sys.argv[-1]) if len(sys.argv) > 1 else os.getcwd()
TEX = os.path.join(PROJ, "textures")
FPS, F_END = 24, 456
random.seed(42)

bpy.ops.wm.read_factory_settings(use_empty=True)
scn = bpy.context.scene
scn.frame_start, scn.frame_end = 1, F_END
scn.render.fps = FPS
bpy.context.preferences.edit.keyframe_new_interpolation_type = 'LINEAR'

# ----------------------------------------------------------------- helpers
def smooth(t): t = max(0, min(1, t)); return t * t * (3 - 2 * t)
EASE = {
    'lin': lambda t: t,
    'smooth': smooth,
    'in': lambda t: t * t,
    'out': lambda t: 1 - (1 - t) ** 2,
    'in3': lambda t: t ** 3,
    'out3': lambda t: 1 - (1 - t) ** 3,
    'hold': lambda t: 0.0 if t < 1 else 1.0,
}

class Track:
    """Piecewise keyed value: keys = [(frame, value, ease_into_this_key), ...]"""
    def __init__(self, keys):
        self.k = [(k[0], k[1], k[2] if len(k) > 2 else 'smooth') for k in keys]
    def __call__(self, f):
        k = self.k
        if f <= k[0][0]: return k[0][1]
        for (f0, v0, _), (f1, v1, e) in zip(k, k[1:]):
            if f <= f1:
                t = (f - f0) / (f1 - f0)
                return v0 + (v1 - v0) * EASE[e](t)
        return k[-1][1]

def mat(name, color, rough=0.5, metal=0.0, emit=None, emit_str=0.0, coat=0.0, alpha=1.0, trans=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if coat: b.inputs["Coat Weight"].default_value = coat
    if trans: b.inputs["Transmission Weight"].default_value = trans
    if emit:
        b.inputs["Emission Color"].default_value = (*emit, 1)
        b.inputs["Emission Strength"].default_value = emit_str
    return m

def link(ob):
    bpy.context.collection.objects.link(ob)
    return ob

def box(name, size, loc, material, bevel=0.0, parent=None, rot=(0, 0, 0)):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector((v.co.x * size[0], v.co.y * size[1], v.co.z * size[2]))
    bm.to_mesh(me); bm.free()
    ob = link(bpy.data.objects.new(name, me))
    ob.location = loc; ob.rotation_euler = [radians(a) for a in rot]
    me.materials.append(material)
    if bevel:
        md = ob.modifiers.new("bevel", 'BEVEL'); md.width = bevel; md.segments = 3
        md.limit_method = 'NONE'
        for p in me.polygons: p.use_smooth = True
    if parent: ob.parent = parent
    return ob

def cyl(name, r, depth, loc, material, rot=(0, 0, 0), parent=None, verts=32, smooth_=True):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=verts, radius1=r, radius2=r, depth=depth)
    bm.to_mesh(me); bm.free()
    if smooth_:
        for p in me.polygons: p.use_smooth = len(p.vertices) == 4
    ob = link(bpy.data.objects.new(name, me))
    ob.location = loc; ob.rotation_euler = [radians(a) for a in rot]
    me.materials.append(material)
    if parent: ob.parent = parent
    return ob

def sphere(name, r, loc, material, parent=None):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=16, radius=r)
    bm.to_mesh(me); bm.free()
    for p in me.polygons: p.use_smooth = True
    ob = link(bpy.data.objects.new(name, me))
    ob.location = loc; me.materials.append(material)
    if parent: ob.parent = parent
    return ob

def limb(name, r, length, material, parent, loc):
    """Capsule with origin at its top joint, extending along -Z (rotation pivots at the joint)."""
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=16, radius1=r, radius2=r, depth=length)
    for v in bm.verts: v.co.z -= length / 2
    bm.to_mesh(me); bm.free()
    for p in me.polygons: p.use_smooth = len(p.vertices) == 4
    ob = link(bpy.data.objects.new(name, me))
    me.materials.append(material)
    ob.parent = parent; ob.location = loc
    sphere(name + "_joint", r * 1.08, (0, 0, -length), material, parent=ob)
    return ob

def empty(name, loc=(0, 0, 0), parent=None):
    ob = link(bpy.data.objects.new(name, None))
    ob.location = loc
    if parent: ob.parent = parent
    return ob

def text(name, body, size, loc, rot, material, parent=None, extrude=0.02):
    cu = bpy.data.curves.new(name, 'FONT'); cu.body = body; cu.size = size
    cu.align_x = 'CENTER'; cu.align_y = 'CENTER'; cu.extrude = extrude
    ob = link(bpy.data.objects.new(name, cu))
    ob.location = loc; ob.rotation_euler = [radians(a) for a in rot]
    cu.materials.append(material)
    if parent: ob.parent = parent
    return ob

def key(ob, f, loc=None, rot=None, scale=None):
    if loc is not None: ob.location = loc; ob.keyframe_insert("location", frame=f)
    if rot is not None: ob.rotation_euler = rot; ob.keyframe_insert("rotation_euler", frame=f)
    if scale is not None: ob.scale = scale; ob.keyframe_insert("scale", frame=f)

# ----------------------------------------------------------------- materials
M = {
    'desk': None,
    'black_plastic': mat("BlackPlastic", (0.015, 0.015, 0.018), 0.35, coat=0.4),
    'bus_paint': mat("BusPaint", (1.0, 0.42, 0.02), 0.28, coat=1.0),
    'bus_stripe': mat("BusStripe", (0.75, 0.04, 0.03), 0.3, coat=1.0),
    'mini_paint': mat("MiniPaint", (0.85, 0.87, 0.9), 0.25, coat=1.0),
    'mini_stripe': mat("MiniStripe", (0.03, 0.2, 0.85), 0.3, coat=1.0),
    'glass': mat("Glass", (0.02, 0.05, 0.08), 0.05, metal=0.2, coat=1.0),
    'tire': mat("Tire", (0.02, 0.02, 0.02), 0.85),
    'chrome': mat("Chrome", (0.9, 0.9, 0.92), 0.12, metal=1.0),
    'headlight': mat("Headlight", (1, 1, 0.9), 0.2, emit=(1, 0.95, 0.8), emit_str=8),
    'taillight': mat("Taillight", (0.8, 0.02, 0.02), 0.2, emit=(1, 0.05, 0.02), emit_str=5),
    'sign': mat("SignLED", (0.1, 0.05, 0), 0.4, emit=(1.0, 0.55, 0.05), emit_str=6),
    'stick': mat("Stickman", (0.01, 0.01, 0.012), 0.25, coat=0.6),
    'white': mat("White", (0.9, 0.9, 0.9), 0.4),
    'key': mat("Keycap", (0.05, 0.05, 0.06), 0.5),
    'led': mat("LED", (0.1, 0.5, 1), 0.3, emit=(0.2, 0.6, 1), emit_str=10),
    'mug': mat("Mug", (0.8, 0.1, 0.12), 0.2, coat=1.0),
    'wall': mat("Wall", (0.09, 0.1, 0.13), 0.9),
}

# procedural wood desk
dm = bpy.data.materials.new("DeskWood"); dm.use_nodes = True
nt = dm.node_tree; N = nt.nodes; L = nt.links
bsdf = N["Principled BSDF"]
tc = N.new("ShaderNodeTexCoord"); mp = N.new("ShaderNodeMapping")
mp.inputs["Scale"].default_value = (0.04, 1.2, 1.0)
wave = N.new("ShaderNodeTexNoise"); wave.inputs["Scale"].default_value = 2.5
wave.inputs["Detail"].default_value = 10; wave.inputs["Distortion"].default_value = 1.5
noise = N.new("ShaderNodeTexNoise"); noise.inputs["Scale"].default_value = 40
ramp = N.new("ShaderNodeValToRGB")
ramp.color_ramp.elements[0].color = (0.16, 0.07, 0.03, 1)
ramp.color_ramp.elements[1].color = (0.42, 0.22, 0.1, 1)
mix = N.new("ShaderNodeMix"); mix.data_type = 'RGBA'; mix.inputs["Factor"].default_value = 0.15
L.new(tc.outputs["Object"], mp.inputs["Vector"]); L.new(mp.outputs["Vector"], wave.inputs["Vector"])
L.new(wave.outputs["Fac"], ramp.inputs["Fac"])
ramp.color_ramp.elements[0].position = 0.35; ramp.color_ramp.elements[1].position = 0.65
L.new(ramp.outputs["Color"], mix.inputs[6]); L.new(noise.outputs["Color"], mix.inputs[7])
L.new(mix.outputs[2], bsdf.inputs["Base Color"])
bsdf.inputs["Roughness"].default_value = 0.32
bsdf.inputs["Coat Weight"].default_value = 0.5
M['desk'] = dm

# voxel material: colour from Object Info (each clone gets its own object colour)
vm = bpy.data.materials.new("VoxelMat"); vm.use_nodes = True
oi = vm.node_tree.nodes.new("ShaderNodeObjectInfo")
vb = vm.node_tree.nodes["Principled BSDF"]
vm.node_tree.links.new(oi.outputs["Color"], vb.inputs["Base Color"])
vm.node_tree.links.new(oi.outputs["Color"], vb.inputs["Emission Color"])
vb.inputs["Emission Strength"].default_value = 0.6
vb.inputs["Roughness"].default_value = 0.3
vb.inputs["Coat Weight"].default_value = 1.0
M['voxel'] = vm

# screen material: emission mix of normal / cracked desktop, keyed switch
sm = bpy.data.materials.new("Screen"); sm.use_nodes = True
nt = sm.node_tree; N = nt.nodes; L = nt.links
for n in list(N): N.remove(n)
out = N.new("ShaderNodeOutputMaterial")
em = N.new("ShaderNodeEmission")
img1 = N.new("ShaderNodeTexImage"); img1.image = bpy.data.images.load(os.path.join(TEX, "desktop.png"))
img2 = N.new("ShaderNodeTexImage"); img2.image = bpy.data.images.load(os.path.join(TEX, "desktop_cracked.png"))
smix = N.new("ShaderNodeMix"); smix.data_type = 'RGBA'
L.new(img1.outputs["Color"], smix.inputs[6]); L.new(img2.outputs["Color"], smix.inputs[7])
L.new(smix.outputs[2], em.inputs["Color"])
gloss = N.new("ShaderNodeBsdfGlossy"); gloss.inputs["Roughness"].default_value = 0.08
gloss.inputs["Color"].default_value = (0.04, 0.04, 0.045, 1)
addsh = N.new("ShaderNodeAddShader")
L.new(em.outputs[0], addsh.inputs[0]); L.new(gloss.outputs[0], addsh.inputs[1])
L.new(addsh.outputs[0], out.inputs["Surface"])
fac = smix.inputs["Factor"]; stren = em.inputs["Strength"]
fac.default_value = 0; fac.keyframe_insert("default_value", frame=361)
fac.default_value = 1; fac.keyframe_insert("default_value", frame=362)
for f, s in [(1, 1.15), (361, 1.15), (362, 5), (363, 0.3), (365, 2), (366, 0.5), (368, 1.4), (371, 0.7), (374, 1.15)]:
    stren.default_value = s; stren.keyframe_insert("default_value", frame=f)
M['screen'] = sm

# ----------------------------------------------------------------- set: desk, monitor, wall, props
desk = box("Desk", (140, 60, 1), (0, 0, -0.5), M['desk'])
wall = box("Wall", (160, 1, 70), (0, 20, 20), M['wall'])

mon = empty("Monitor", (0, 0, -1.2))
box("Bezel", (33.2, 0.8, 19.2), (0, 8.45, 11.5), M['black_plastic'], bevel=0.25, parent=mon)
scr_me = bpy.data.meshes.new("ScreenMesh")
scr_me.from_pydata([(-16, 0, 2.5), (16, 0, 2.5), (16, 0, 20.5), (-16, 0, 20.5)], [], [(0, 1, 2, 3)])
scr_me.uv_layers.new(name="UV")
for li, uv in zip(scr_me.loops, [(0, 0), (1, 0), (1, 1), (0, 1)]):
    scr_me.uv_layers[0].data[li.index].uv = uv
screen = link(bpy.data.objects.new("Screen", scr_me)); screen.location = (0, 8.0, 0)
scr_me.materials.append(M['screen']); screen.parent = mon
box("StandNeck", (3, 1.2, 6), (0, 10.2, 4.2), M['black_plastic'], bevel=0.2, parent=mon)
box("StandBase", (10, 6, 0.4), (0, 9.5, 1.4), M['black_plastic'], bevel=0.15, parent=mon)
cyl("PowerLED", 0.12, 0.1, (14.5, 8.03, 2.2), M['led'], rot=(90, 0, 0), parent=mon)
text("Brand", "VIEWBOX", 0.45, (0, 8.02, 2.2), (90, 0, 0), M['chrome'], parent=mon, extrude=0.01)

# keyboard (array-modifier keys)
kb = empty("Keyboard", (-19, -9, 0)); kb.rotation_euler = (0, 0, radians(8))
box("KbBase", (12, 4.2, 0.35), (0, 0, 0.175), M['black_plastic'], bevel=0.1, parent=kb)
k1 = box("Keys", (0.65, 0.65, 0.3), (-5.4, -1.45, 0.45), M['key'], bevel=0.06, parent=kb)
a1 = k1.modifiers.new("arrX", 'ARRAY'); a1.count = 15; a1.relative_offset_displace = (1.12, 0, 0)
a2 = k1.modifiers.new("arrY", 'ARRAY'); a2.count = 5; a2.relative_offset_displace = (0, 1.12, 0)
k1.modifiers.move(0, 2)  # bevel after arrays
# mouse + mug
mouse = sphere("Mouse", 1, (17, -7, 0.35), M['black_plastic']); mouse.scale = (0.75, 1.15, 0.45)
cyl("MouseWheel", 0.15, 0.12, (17, -7.45, 0.8), M['chrome'], rot=(0, 90, 0))
mug = cyl("Mug", 1.0, 2.4, (24, 4, 1.2), M['mug'])
cyl("Coffee", 0.92, 0.05, (24, 4, 2.25), mat("Coffee", (0.08, 0.03, 0.01), 0.05))
handle = bpy.data.meshes.new("Handle"); bm = bmesh.new()
bmesh.ops.create_circle(bm, segments=16, radius=0.6)
bm.to_mesh(handle); bm.free()
hob = link(bpy.data.objects.new("MugHandle", handle)); hob.location = (25.0, 4, 1.2); hob.rotation_euler = (radians(90), 0, 0)
sk = hob.modifiers.new("skin", 'SKIN'); hob.modifiers.new("sub", 'SUBSURF').levels = 2
for v in handle.skin_vertices[0].data: v.radius = (0.15, 0.15)
handle.materials.append(M['mug'])
# sticky notes on the bezel
for i, (x, z, c) in enumerate([(15.0, 20.5, (1, 0.9, 0.2)), (13.3, 20.8, (0.4, 1, 0.5))]):
    n = box(f"Sticky{i}", (1.4, 0.02, 1.4), (x, 8.03, z), mat(f"Sticky{i}", c, 0.8)); n.rotation_euler = (0, radians(8 - 14 * i), 0)

# ----------------------------------------------------------------- vehicles
def wheel(name, r, w, loc, parent, hub_mat):
    t = cyl(name, r, w, loc, M['tire'], rot=(90, 0, 0), parent=parent)
    cyl(name + "_hub", r * 0.55, w * 1.04, (0, 0, 0), hub_mat, parent=t)
    box(name + "_spoke", (r * 0.9, r * 0.14, w * 1.08), (0, 0, 0), M['black_plastic'], parent=t)
    box(name + "_spoke2", (r * 0.14, r * 0.9, w * 1.08), (0, 0, 0), M['black_plastic'], parent=t)
    return t

def build_bus():
    root = empty("Bus")
    CZ = 1.7  # root pivot at body centre height; parts are relative to that
    def P(x, y, z): return (x, y, z - CZ)
    body = box("BusBody", (9, 2.8, 2.6), P(0, 0, 1.95), M['bus_paint'], bevel=0.22, parent=root)
    box("BusRoofAC", (2.6, 1.6, 0.35), P(-1.5, 0, 3.35), M['white'], bevel=0.1, parent=root)
    box("BusHatch", (1.0, 1.0, 0.15), P(1.6, 0, 3.3), M['black_plastic'], bevel=0.05, parent=root)
    for s in (-1, 1):
        box(f"BusWin{s}", (7.4, 0.05, 0.95), P(-0.2, s * 1.41, 2.55), M['glass'], parent=root)
        box(f"BusStripe{s}", (8.7, 0.04, 0.22), P(0, s * 1.415, 1.65), M['bus_stripe'], parent=root)
        for i in range(7):
            box(f"BusPillar{s}{i}", (0.12, 0.07, 0.97), P(-3.6 + i * 1.12, s * 1.42, 2.55), M['black_plastic'], parent=root)
        for x in (-3, 3):
            wheel(f"BusWheel{s}{x}", 0.62, 0.55, P(x, s * 1.2, 0.62), root, M['chrome'])
        box(f"BusArch{s}{3}", (1.6, 0.06, 0.2), P(3, s * 1.41, 1.3), M['black_plastic'], parent=root)
        box(f"BusArch{s}{-3}", (1.6, 0.06, 0.2), P(-3, s * 1.41, 1.3), M['black_plastic'], parent=root)
    box("BusDoor", (1.1, 0.06, 2.1), P(3.3, -1.42, 1.65), M['glass'], parent=root)
    box("BusWindshield", (0.05, 2.5, 1.2), P(4.51, 0, 2.45), M['glass'], parent=root)
    box("BusRearWin", (0.05, 2.3, 0.8), P(-4.51, 0, 2.6), M['glass'], parent=root)
    box("BusSign", (0.06, 2.0, 0.32), P(4.52, 0, 3.0), M['sign'], parent=root)
    box("BusBumperF", (0.25, 2.9, 0.35), P(4.55, 0, 0.85), M['black_plastic'], bevel=0.06, parent=root)
    box("BusBumperR", (0.25, 2.9, 0.35), P(-4.55, 0, 0.85), M['black_plastic'], bevel=0.06, parent=root)
    for s in (-1, 1):
        cyl(f"BusHead{s}", 0.2, 0.08, P(4.52, s * 1.0, 1.3), M['headlight'], rot=(0, 90, 0), parent=root)
        box(f"BusTail{s}", (0.06, 0.3, 0.5), P(-4.52, s * 1.1, 1.5), M['taillight'], parent=root)
        box(f"BusMirror{s}", (0.1, 0.12, 0.5), P(4.6, s * 1.6, 2.4), M['black_plastic'], parent=root)
    text("BusText", "CITY 42", 0.55, P(-0.5, -1.445, 1.95), (90, 0, 0), M['white'], parent=root)
    text("BusText2", "CITY 42", 0.55, P(-0.5, 1.445, 1.95), (90, 0, 180), M['white'], parent=root)
    text("BusSignText", "42 EXPRESS", 0.2, P(4.56, 0, 3.0), (90, 0, 90), M['black_plastic'], parent=root, extrude=0.01)
    return root, CZ

def build_minibus():
    root = empty("Minibus")
    CZ = 1.3
    def P(x, y, z): return (x, y, z - CZ)
    box("MiniBody", (5.4, 2.2, 2.0), P(-0.2, 0, 1.55), M['mini_paint'], bevel=0.25, parent=root)
    box("MiniHood", (1.0, 2.2, 1.0), P(2.7, 0, 1.05), M['mini_paint'], bevel=0.25, parent=root)
    box("MiniWindshield", (0.9, 2.0, 0.08), P(2.35, 0, 2.05), M['glass'], rot=(0, -50, 0), parent=root)
    for s in (-1, 1):
        box(f"MiniWin{s}", (3.8, 0.05, 0.7), P(-0.5, s * 1.11, 2.0), M['glass'], parent=root)
        box(f"MiniStripe{s}", (5.3, 0.04, 0.25), P(0.1, s * 1.115, 1.25), M['mini_stripe'], parent=root)
        for x in (-1.8, 2.1):
            wheel(f"MiniWheel{s}{x}", 0.45, 0.4, P(x, s * 0.95, 0.45), root, M['chrome'])
        cyl(f"MiniHead{s}", 0.15, 0.06, P(3.21, s * 0.75, 1.1), M['headlight'], rot=(0, 90, 0), parent=root)
        box(f"MiniTail{s}", (0.05, 0.22, 0.4), P(-2.91, s * 0.85, 1.5), M['taillight'], parent=root)
    box("MiniBumper", (0.2, 2.3, 0.3), P(3.25, 0, 0.7), M['black_plastic'], bevel=0.05, parent=root)
    box("MiniRack", (3.0, 1.8, 0.12), P(-0.5, 0, 2.65), M['black_plastic'], parent=root)
    text("MiniText", "mini 42", 0.4, P(-0.6, -1.14, 1.6), (90, 0, 0), M['mini_stripe'], parent=root)
    return root, CZ

bus, BUS_CZ = build_bus()
mini, MINI_CZ = build_minibus()

# ----------------------------------------------------------------- stickman rig (object hierarchy)
stick = empty("Stickman")
hips = empty("Hips", (0, 0, 1.55), stick)
torso = limb("Torso", 0.13, 1.0, M['stick'], hips, (0, 0, 0))
# torso limb points down by construction; flip it to point up
torso.data.transform(__import__('mathutils').Matrix.Rotation(pi, 4, 'X'))
for c in torso.children: c.location = (0, 0, 1.0)
head = sphere("Head", 0.34, (0, 0, 0.42), M['stick'], parent=empty("Neck", (0, 0, 1.0), torso))
neck = head.parent
cyl("NeckRod", 0.09, 0.3, (0, 0, 0.12), M['stick'], parent=neck)
J = {}
for side, sy in (("L", -1), ("R", 1)):
    J['ua' + side] = limb("UpperArm" + side, 0.1, 0.68, M['stick'], torso, (0, sy * 0.2, 0.88))
    J['fa' + side] = limb("Forearm" + side, 0.095, 0.62, M['stick'], J['ua' + side], (0, 0, -0.68))
    sphere("Fist" + side, 0.15, (0, 0, -0.66), M['stick'], parent=J['fa' + side])
    J['th' + side] = limb("Thigh" + side, 0.11, 0.8, M['stick'], hips, (0, sy * 0.16, 0))
    J['sh' + side] = limb("Shin" + side, 0.1, 0.75, M['stick'], J['th' + side], (0, 0, -0.8))
    foot = box("Foot" + side, (0.36, 0.16, 0.1), (-0.12, 0, -0.78), M['stick'], bevel=0.04, parent=J['sh' + side])
J['torso'] = torso; J['head'] = neck

# poses: joint -> (rx, ry) degrees. ry>0 swings a hanging limb forward (-X = facing dir).
# torso/head point up, so for them ry<0 is a forward lean.
POSES = {
 'idle':   dict(torso=(0, 0), head=(0, 0), uaL=(-8, 10), faL=(0, 15), uaR=(8, -10), faR=(0, 15),
                thL=(0, 8), shL=(0, -8), thR=(0, -8), shR=(0, -4), hz=0),
 'stance': dict(torso=(0, -10), head=(0, 5), uaL=(-10, 55), faL=(0, 100), uaR=(10, 25), faR=(0, 115),
                thL=(0, 30), shL=(0, -32), thR=(0, -25), shR=(0, -15), hz=-0.15),
 'fall':   dict(torso=(0, 8), head=(0, -10), uaL=(-50, 150), faL=(0, 10), uaR=(50, 140), faR=(0, 15),
                thL=(0, 15), shL=(0, -40), thR=(0, -20), shR=(0, -50), hz=0),
 'tuck':   dict(torso=(0, -30), head=(0, 10), uaL=(-30, 110), faL=(0, 50), uaR=(30, 110), faR=(0, 50),
                thL=(0, 110), shL=(0, -130), thR=(0, 100), shR=(0, -125), hz=0.3),
 'land':   dict(torso=(0, -45), head=(0, 35), uaL=(-30, -50), faL=(0, 30), uaR=(15, 70), faR=(0, 5),
                thL=(0, 95), shL=(0, -125), thR=(0, 5), shR=(0, -115), hz=-0.75),
 'chamber':dict(torso=(0, 20), head=(0, -10), uaL=(-20, 40), faL=(0, 90), uaR=(20, -30), faR=(0, 60),
                thL=(0, 80), shL=(0, -120), thR=(0, -5), shR=(0, -5), hz=0),
 'kick':   dict(torso=(0, 40), head=(0, -30), uaL=(-50, -40), faL=(0, 40), uaR=(50, 70), faR=(0, 40),
                thL=(0, 95), shL=(0, 0), thR=(0, -15), shR=(0, -5), hz=0),
 'windup': dict(torso=(0, 18), head=(0, -12), uaR=(15, -60), faR=(0, 125), uaL=(-10, 60), faL=(0, 85),
                thL=(0, 38), shL=(0, -30), thR=(0, -32), shR=(0, -10), hz=-0.3),
 'punch':  dict(torso=(0, -28), head=(0, 18), uaR=(5, 95), faR=(0, 0), uaL=(-15, -35), faL=(0, 100),
                thL=(0, 50), shL=(0, -45), thR=(0, -42), shR=(0, -5), hz=-0.35),
 'victory':dict(torso=(0, 3), head=(0, 12), uaL=(-125, 25), faL=(-35, 0), uaR=(125, 25), faR=(35, 0),
                thL=(-14, 0), shL=(0, 0), thR=(14, 0), shR=(0, 0), hz=0),
}
POSE_KEYS = [(1, 'fall'), (169, 'fall'), (176, 'tuck'), (180, 'fall'), (183, 'land'), (194, 'land'), (206, 'stance'),
             (238, 'stance'), (242, 'tuck'), (256, 'tuck'), (260, 'stance'), (263, 'chamber'), (267, 'kick'),
             (275, 'kick'), (285, 'stance'), (326, 'stance'), (333, 'windup'), (337, 'punch'), (352, 'punch'),
             (366, 'stance'), (388, 'stance'), (391, 'tuck'), (397, 'victory')]

def pose_at(f):
    ks = POSE_KEYS
    if f <= ks[0][0]: a = b = ks[0][1]; t = 0
    elif f >= ks[-1][0]: a = b = ks[-1][1]; t = 0
    else:
        for (f0, p0), (f1, p1) in zip(ks, ks[1:]):
            if f0 <= f <= f1: a, b, t = p0, p1, smooth((f - f0) / (f1 - f0)); break
    pa, pb = POSES[a], POSES[b]
    out = {}
    for j in set(pa) | set(pb):
        va = pa.get(j, (0, 0) if j != 'hz' else 0); vb = pb.get(j, (0, 0) if j != 'hz' else 0)
        if j == 'hz': out[j] = va + (vb - va) * t
        else: out[j] = (va[0] + (vb[0] - va[0]) * t, va[1] + (vb[1] - va[1]) * t)
    return out

# ----------------------------------------------------------------- motion tracks
S_x = Track([(1, 11), (240, 11), (260, 10, 'smooth'), (263, 10), (267, 10.6, 'out'), (280, 10.4),
             (333, 10.4), (337, 9.7, 'out'), (341, 9.7), (352, 11.6, 'out3'), (400, 11.6)])
S_z = Track([(1, 120), (168, 120, 'hold'), (169, 17), (183, 0, 'in'), (240, 0), (250, 4.6, 'out'), (260, 0, 'in'),
             (388, 0), (393, 1.4, 'out'), (398, 0, 'in')])
S_ry = Track([(1, 0), (242, 0), (258, -360, 'smooth')])
S_rz = Track([(1, 0), (258, 0), (264, 180, 'smooth'), (305, 180), (313, 360, 'smooth'), (388, 360), (400, 495, 'smooth')])

B_x = Track([(1, -34), (62, -6.5, 'out3'), (316, -6.5), (338, 4.2, 'in'), (341, 4.2), (362, -3, 'out')])
B_y = Track([(1, 0), (341, 0), (362, 5.3, 'out'), (378, 4.6, 'smooth')])
B_z = Track([(1, BUS_CZ), (341, BUS_CZ), (352, 12.5, 'out'), (362, 9.5, 'in'), (376, 1.45, 'in'), (380, 2.4, 'out'),
             (384, 1.45, 'in')])
B_rx = Track([(1, 0), (362, 0), (376, 90, 'smooth')])
B_ry = Track([(1, 0), (341, 0), (362, -250, 'out'), (376, -360, 'smooth')])
B_rz = Track([(1, 0), (341, 0), (362, 12, 'out'), (376, 20, 'smooth')])
B_sx = Track([(1, 1), (338, 1), (341, 0.84, 'out'), (346, 0.92, 'smooth')])

Mi_x = Track([(1, 4.5), (236, 4.5), (252, 12, 'in'), (258, 14.5, 'out'), (269, 14.5), (292, 21, 'out')])
Mi_z = Track([(1, MINI_CZ), (269, MINI_CZ), (279, 6.5, 'out'), (292, MINI_CZ, 'in'), (296, MINI_CZ + 0.6, 'out'),
              (300, MINI_CZ, 'in')])
Mi_y = Track([(1, 0), (269, 0), (292, -1.5, 'out')])
Mi_ry = Track([(1, 0), (269, 0), (292, 540, 'out')])
Mi_rz = Track([(1, 0), (269, 0), (292, -25, 'out')])
Mi_s = Track([(1, 0), (151, 0, 'hold'), (152, 1.18), (156, 0.94, 'smooth'), (160, 1.0, 'smooth')])

def noise1(f, seed, amp):
    return amp * (sin(f * 1.7 + seed) * 0.6 + sin(f * 3.1 + seed * 2.3) * 0.4)

bus_wheels = [o for o in bus.children if o.name.startswith("BusWheel") and "_" not in o.name]
mini_wheels = [o for o in mini.children if o.name.startswith("MiniWheel") and "_" not in o.name]

# ----------------------------------------------------------------- bake per-frame keys
for f in range(1, F_END + 1):
    # bus
    jit = noise1(f, 1, 0.05) if 84 <= f <= 146 else 0.0          # shaking while it clones
    rumble = 0.03 * sin(f * 2.2) if f < 62 or 316 <= f <= 338 else 0.0
    bx = B_x(f)
    key(bus, f, loc=(bx + jit * 0.5, B_y(f), B_z(f) + rumble + abs(jit)),
        rot=(radians(B_rx(f)), radians(B_ry(f) + jit * 20), radians(B_rz(f))),
        scale=(B_sx(f), 1, 1 + (1 - B_sx(f)) * 0.5))
    for w in bus_wheels:
        key(w, f, rot=(radians(90), (bx + 34) / 0.62 + (f / 3 if f > 341 else 0), 0))
    # minibus
    mx = Mi_x(f)
    rev = noise1(f, 7, 0.04) if 217 <= f <= 236 else 0.0
    key(mini, f, loc=(mx + rev, Mi_y(f), Mi_z(f) + abs(rev)),
        rot=(radians(rev * 30), radians(Mi_ry(f) + (-6 if 236 <= f <= 246 else 0)), radians(Mi_rz(f))),
        scale=(Mi_s(f),) * 3)
    for w in mini_wheels:
        key(w, f, rot=(radians(90), (mx - 4.5) / 0.45 + (f / 2 if 217 <= f <= 236 else 0), 0))
    # stickman
    key(stick, f, loc=(S_x(f), 0, S_z(f)), rot=(0, 0, radians(S_rz(f))))
    p = pose_at(f)
    key(hips, f, loc=(0, 0, 1.55 + p['hz']), rot=(0, radians(S_ry(f)), 0))
    for j, ob in J.items():
        rx, ry = p.get(j, (0, 0))
        key(ob, f, rot=(radians(rx), radians(ry), 0))

# ----------------------------------------------------------------- MoGraph-style voxel cloner
# Grid cloner filling the minibus volume; a "step effector" staggers each clone's flight
# out of the bus roof hatch; colour comes from a shader effector (object colour per clone).
vox_me = bpy.data.meshes.new("Voxel"); bm = bmesh.new()
bmesh.ops.create_cube(bm, size=0.4); bm.to_mesh(vox_me); bm.free()
vox_me.materials.append(M['voxel'])
vox_col = bpy.data.collections.new("VoxelCloner"); scn.collection.children.link(vox_col)
SP = 0.45
cells = []
for ix in range(12):
    for iy in range(5):
        for iz in range(5):
            x = 4.5 - 2.7 + SP / 2 + ix * SP
            y = -1.125 + SP / 2 + iy * SP
            z = 0.2 + SP / 2 + iz * SP
            if iz == 0 and not (ix in (1, 2, 3, 8, 9, 10)): continue  # wheels only at bottom row
            cells.append((ix, iy, iz, x, y, z))
cells.sort(key=lambda c: (c[2], c[0], c[1]))
n = len(cells)
for i, (ix, iy, iz, x, y, z) in enumerate(cells):
    if iz == 0: col = (0.02, 0.02, 0.02)
    elif iz == 3 and 1 <= ix <= 9: col = (0.05, 0.15, 0.35)
    elif iz == 2: col = (0.03, 0.2, 0.9)
    else: col = (0.9, 0.92, 0.95)
    ob = bpy.data.objects.new(f"Clone{i:03d}", vox_me); vox_col.objects.link(ob)
    ob.color = (*col, 1)
    start = int(84 + i / n * 50)
    src = Vector((1.6 + random.uniform(-0.3, 0.3) - 6.5, random.uniform(-0.3, 0.3), 3.5))
    dst = Vector((x, y, z))
    ctrl = (src + dst) / 2 + Vector((0, 0, 4.5 + random.uniform(-1, 1)))
    spin = Vector([random.uniform(-6, 6) for _ in range(3)])
    key(ob, start - 1, loc=src, rot=(0, 0, 0), scale=(0, 0, 0))
    dur = 13
    for k in range(dur + 1):
        t = k / dur
        pnt = (1 - t) ** 2 * src + 2 * (1 - t) * t * ctrl + t * t * dst
        s = min(1, t * 4)
        key(ob, start + k, loc=pnt, rot=tuple(spin * (1 - t) ** 2), scale=(s, s, s))
    key(ob, start + dur + 1, scale=(1.3,) * 3)
    key(ob, start + dur + 3, scale=(1,) * 3)
    key(ob, 151, scale=(1,) * 3)
    key(ob, 152, scale=(0,) * 3)

# ----------------------------------------------------------------- lights & world
def light(name, kind, loc, rot, energy, color=(1, 1, 1), size=1.0):
    ld = bpy.data.lights.new(name, kind); ld.energy = energy; ld.color = color
    if kind == 'AREA': ld.size = size
    if kind == 'SUN': ld.angle = radians(3)
    ob = link(bpy.data.objects.new(name, ld)); ob.location = loc; ob.rotation_euler = [radians(a) for a in rot]
    return ob

light("Sun", 'SUN', (0, 0, 30), (40, 10, 35), 3.2, (1, 0.93, 0.82))
light("Fill", 'AREA', (6, -25, 14), (65, 0, 0), 9000, (0.75, 0.85, 1), size=20)
light("Rim", 'AREA', (-20, 14, 16), (-60, 0, -125), 5000, (1, 0.6, 0.3), size=8)
scr_light = light("ScreenGlow", 'AREA', (0, 7.6, 11.5), (-90, 0, 0), 2500, (0.6, 0.8, 1), size=30)
scr_light.data.shape = 'RECTANGLE'; scr_light.data.size = 32; scr_light.data.size_y = 18
for f, e in [(1, 2500), (361, 2500), (362, 9000), (363, 400), (365, 3000), (366, 800), (368, 2500), (371, 1200), (374, 2500)]:
    scr_light.data.energy = e; scr_light.data.keyframe_insert("energy", frame=f)

world = bpy.data.worlds.new("World"); scn.world = world; world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.015, 0.02, 0.035, 1)
world.node_tree.nodes["Background"].inputs["Strength"].default_value = 1.0

# ----------------------------------------------------------------- orthographic / isometric cameras
ISO = math.degrees(math.atan(math.sqrt(2)))  # 54.7356 deg: true isometric tilt

def ortho_cam(name, rot, keys):
    """keys: [(frame, target(x,y,z), ortho_scale)] - camera placed 80 units back along its view axis."""
    cd = bpy.data.cameras.new(name); cd.type = 'ORTHO'; cd.clip_end = 400
    cam = link(bpy.data.objects.new(name, cd))
    cam.rotation_euler = Euler([radians(a) for a in rot])
    fwd = cam.rotation_euler.to_matrix() @ Vector((0, 0, -1))
    for f, tgt, sc in keys:
        cam.location = Vector(tgt) - fwd * 80; cam.keyframe_insert("location", frame=f)
        cd.ortho_scale = sc; cd.keyframe_insert("ortho_scale", frame=f)
    return cam

camA = ortho_cam("CamA_Iso", (ISO, 0, 45), [(1, (-9, 2, 3), 36), (72, (-6, 2, 3), 30)])
camB = ortho_cam("CamB_FrontOrtho", (90, 0, 0), [(73, (-1, 0, 4.3), 23.5), (168, (-0.5, 0, 4.0), 21)])
camC = ortho_cam("CamC_IsoReverse", (ISO, 0, -45), [(169, (11, 0, 2.2), 13), (216, (11, 0, 1.6), 10.5)])
camD = ortho_cam("CamD_FrontOrtho", (90, 0, 0), [(217, (8.5, 0, 3.4), 15.5), (300, (9.5, 0, 3.4), 15.5)])
camE1 = ortho_cam("CamE1_Iso", (ISO, 0, 45), [(301, (2, 0, 1.5), 23), (333, (4, 0, 1.5), 20)])
camE2 = ortho_cam("CamE2_FrontClose", (90, 0, 0), [(334, (8.2, 0, 2.2), 10), (347, (8.0, 0, 2.2), 11.5)])
camE3 = ortho_cam("CamE3_Iso", (ISO, 0, 45), [(348, (0, 3, 6.5), 30), (380, (2, 2, 4.5), 28)])
camF = ortho_cam("CamF_IsoPullback", (ISO, 0, 45), [(381, (11.6, 0, 2), 9), (420, (8, 1, 2.5), 22), (456, (7, 1.5, 3), 30)])

shots = [(1, camA), (73, camB), (169, camC), (217, camD), (301, camE1), (334, camE2), (348, camE3), (381, camF)]
for f, c in shots:
    m = scn.timeline_markers.new(c.name, frame=f); m.camera = c
scn.camera = camA

# ----------------------------------------------------------------- render settings
r = scn.render
r.engine = 'CYCLES'
scn.cycles.device = 'CPU'
scn.cycles.samples = 20
scn.cycles.use_denoising = True
scn.cycles.denoiser = 'OPENIMAGEDENOISE'
scn.cycles.max_bounces = 6
scn.cycles.use_adaptive_sampling = True
r.resolution_x, r.resolution_y, r.resolution_percentage = 1280, 720, 100
r.use_motion_blur = True; r.motion_blur_shutter = 0.45
r.use_persistent_data = True
r.image_settings.file_format = 'PNG'
r.filepath = os.path.join(PROJ, "render", "frames", "f_")
try:
    scn.view_settings.view_transform = 'AgX'; scn.view_settings.look = 'AgX - Punchy'
except Exception as e:
    print("look not set:", e)

# ----------------------------------------------------------------- impact metadata for post (2D screen positions)
IMPACTS = [(183, 2, (11, 0, 0.2), 'land'), (267, 3, (11.9, 0, 1.7), 'kick'),
           (338, 4, (8.8, 0, 2.1), 'punch'), (362, 3, (-3, 7.9, 9.5), 'screen')]
FLASHES = [152]
meta = {'impacts': [], 'flashes': FLASHES, 'end': F_END, 'fps': FPS, 'shot_cuts': [f for f, _ in shots]}
for f, dur, p, kind in IMPACTS:
    scn.frame_set(f)
    cam = [c for fr, c in shots if fr <= f][-1]
    co = world_to_camera_view(scn, cam, Vector(p))
    meta['impacts'].append({'frame': f, 'dur': dur, 'kind': kind, 'uv': [co.x, 1 - co.y]})
scn.frame_set(1)
os.makedirs(os.path.join(PROJ, "render"), exist_ok=True)
with open(os.path.join(PROJ, "render", "meta.json"), "w") as fh:
    json.dump(meta, fh, indent=1)

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(PROJ, "bus_fight.blend"))
print("saved scene with", n, "voxel clones")
