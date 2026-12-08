import bpy, sys, math, json
a = json.loads(sys.argv[sys.argv.index("--") + 1])
W, H, fps, dur, style = a["w"], a["h"], a["fps"], a["dur"], a["style"]
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "CYCLES"; sc.cycles.device = "CPU"; sc.cycles.samples = a.get("samples", 20); sc.cycles.use_denoising = False
sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = W, H, 100
sc.render.fps = fps; sc.frame_start = 1; sc.frame_end = int(dur * fps)
sc.render.film_transparent = True
sc.render.image_settings.file_format = "PNG"; sc.render.image_settings.color_mode = "RGBA"
sc.render.filepath = a["out"] + "/f_"
cd = bpy.data.cameras.new("cam"); cd.type = "ORTHO"; cd.ortho_scale = 12.0
cam = bpy.data.objects.new("cam", cd); sc.collection.objects.link(cam); sc.camera = cam
cam.location = (0, -10, 0); cam.rotation_euler = (math.pi / 2, 0, 0)
for loc, en in (((3, -6, 6), 5.0), ((-4, -6, -2), 2.0)):
    ld = bpy.data.lights.new("l", "SUN"); ld.energy = en
    lo = bpy.data.objects.new("l", ld); sc.collection.objects.link(lo); lo.location = loc; lo.rotation_euler = (math.radians(50), 0, math.radians(20))
txt = a["text"].strip() or "Title"
lines = txt.split("\n"); longest = max(len(x) for x in lines)
cu = bpy.data.curves.new("t", "FONT"); cu.body = txt; cu.align_x = "CENTER"; cu.align_y = "CENTER"
cu.size = max(0.6, min(1.8, 10.6 / max(4, longest) * 1.7)); cu.extrude = 0.06; cu.bevel_depth = 0.012; cu.space_line = 1.1
ob = bpy.data.objects.new("t", cu); sc.collection.objects.link(ob)
r, g, b = [int(a["color"].lstrip("#")[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
m = bpy.data.materials.new("m"); m.use_nodes = True; nt = m.node_tree
for n in list(nt.nodes): nt.nodes.remove(n)
pb = nt.nodes.new("ShaderNodeBsdfPrincipled"); pb.inputs["Base Color"].default_value = (r, g, b, 1); pb.inputs["Roughness"].default_value = 0.35
em = nt.nodes.new("ShaderNodeEmission"); em.inputs["Color"].default_value = (r, g, b, 1); em.inputs["Strength"].default_value = 0.35
ad = nt.nodes.new("ShaderNodeAddShader"); tr = nt.nodes.new("ShaderNodeBsdfTransparent"); mx = nt.nodes.new("ShaderNodeMixShader"); o = nt.nodes.new("ShaderNodeOutputMaterial")
nt.links.new(pb.outputs[0], ad.inputs[0]); nt.links.new(em.outputs[0], ad.inputs[1]); nt.links.new(ad.outputs[0], mx.inputs[1]); nt.links.new(tr.outputs[0], mx.inputs[2]); nt.links.new(mx.outputs[0], o.inputs[0])
cu.materials.append(m)
fac = mx.inputs[0]
F = lambda s: max(1, int(s * fps) + 1)
tin, tout = F(0.6), F(dur - 0.5)
fac.default_value = 1.0; fac.keyframe_insert("default_value", frame=1)
fac.default_value = 0.0; fac.keyframe_insert("default_value", frame=tin)
fac.default_value = 0.0; fac.keyframe_insert("default_value", frame=tout)
fac.default_value = 1.0; fac.keyframe_insert("default_value", frame=F(dur))
def at(frame, loc=None, rot=None, sca=None):
    if loc is not None: ob.location = loc; ob.keyframe_insert("location", frame=frame)
    if rot is not None: ob.rotation_euler = rot; ob.keyframe_insert("rotation_euler", frame=frame)
    if sca is not None: ob.scale = sca; ob.keyframe_insert("scale", frame=frame)
E1 = (1, 1, 1)
if style == "fly":
    at(1, (-16, 0, 0), (0, 0, 0), E1); at(tin, (0.4, 0, 0), (0, 0, 0), E1); at(tin + F(0.15), (0, 0, 0), (0, 0, 0), E1); at(tout, (0, 0, 0), (0, 0, 0), E1); at(F(dur), (16, 0, 0), (0, 0, 0), E1)
elif style == "flip":
    at(1, (0, 0, 0), (0, math.radians(-90), 0), E1); at(tin, (0, 0, 0), (0, 0, 0), E1); at(tout, (0, 0, 0), (math.radians(4), math.radians(8), 0), E1); at(F(dur), (0, 0, 0), (0, math.radians(90), 0), E1)
elif style == "rise":
    at(1, (0, 0, -5), (0, 0, 0), E1); at(tin, (0, 0, 0), (0, 0, 0), E1); at(tout, (0, 0, 0.4), (0, 0, 0), E1); at(F(dur), (0, 0, 1.2), (0, 0, 0), E1)
else:
    at(1, (0, 0, 0), (0, 0, 0), (0.01, 0.01, 0.01)); at(tin - F(0.2), (0, 0, 0), (0, 0, 0), (1.15, 1.15, 1.15)); at(tin, (0, 0, 0), (0, 0, 0), E1); at(tout, (0, 0, 0), (0, 0, 0), E1); at(F(dur), (0, 0, 0), (0, 0, 0), (0.01, 0.01, 0.01))
bpy.ops.render.render(animation=True)
